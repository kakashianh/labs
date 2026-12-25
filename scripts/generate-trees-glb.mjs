// Generates frontend/public/models/trees-ingolstadt.glb from data/trees/ingolstadt-trees.json.
//
// - 36 real OSM natural=tree nodes (ODbL, provenance kept in the JSON) are placed as-is.
// - Additional low-poly trees are scattered deterministically (fixed seed, rejection
//   sampled with ~6 m spacing) inside the OSM landuse=grass / leisure=park polygons.
//   These fillers are synthetic demo dressing, clearly flagged in data/trees/README.md.
//
// Vertices are baked into one local ENU frame (x = east, y = up, z = -north, glTF Y-up)
// so Cesium can place the single merged model with
// Transforms.eastNorthUpToFixedFrame(anchor). Anchor constants live in
// frontend/src/services/tree-layer.ts and MUST match ANCHOR below.
//
// Run: node scripts/generate-trees-glb.mjs

import { readFileSync, writeFileSync, mkdirSync, statSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const ANCHOR = { lon: 11.4235, lat: 48.761, height: 0 }
const SOURCE_SEED = 20261225
const SYNTHETIC_TREE_BUDGET = 180
const MIN_SPACING_M = 5.5

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const data = JSON.parse(readFileSync(resolve(root, 'data/trees/ingolstadt-trees.json'), 'utf8'))

// ---------- geodesy: geodetic -> ECEF -> local ENU ----------
const WGS84_A = 6378137
const WGS84_F = 1 / 298.257223563
const WGS84_E2 = WGS84_F * (2 - WGS84_F)
const DEG = Math.PI / 180

function geodeticToEcef(lonDeg, latDeg, height) {
  const lon = lonDeg * DEG
  const lat = latDeg * DEG
  const sinLat = Math.sin(lat)
  const cosLat = Math.cos(lat)
  const n = WGS84_A / Math.sqrt(1 - WGS84_E2 * sinLat * sinLat)
  return [(n + height) * cosLat * Math.cos(lon), (n + height) * cosLat * Math.sin(lon), (n * (1 - WGS84_E2) + height) * sinLat]
}

const anchorEcef = geodeticToEcef(ANCHOR.lon, ANCHOR.lat, ANCHOR.height)
const lat0 = ANCHOR.lat * DEG
const lon0 = ANCHOR.lon * DEG
const east = [-Math.sin(lon0), Math.cos(lon0), 0]
const north = [-Math.sin(lat0) * Math.cos(lon0), -Math.sin(lat0) * Math.sin(lon0), Math.cos(lat0)]

/** lon/lat -> local ENU metres relative to ANCHOR: {e, n, u} */
function toLocal(lonDeg, latDeg) {
  const p = geodeticToEcef(lonDeg, latDeg, 0)
  const d = [p[0] - anchorEcef[0], p[1] - anchorEcef[1], p[2] - anchorEcef[2]]
  return {
    e: d[0] * east[0] + d[1] * east[1] + d[2] * east[2],
    n: d[0] * north[0] + d[1] * north[1] + d[2] * north[2],
    u: d[0] * 0 + d[1] * 0 + d[2] * 1,
  }
}

// ---------- deterministic PRNG (mulberry32) ----------
function mulberry32(seed) {
  let a = seed >>> 0
  return () => {
    a |= 0
    a = (a + 0x6d2b79f5) | 0
    let t = Math.imul(a ^ (a >>> 15), 1 | a)
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}
const rand = mulberry32(SOURCE_SEED)

// ---------- collect tree positions (local ENU) ----------
const positions = [] // {e, n, h}
for (const tree of data.trees) {
  const p = toLocal(tree.lon, tree.lat)
  positions.push({ e: p.e, n: p.n, h: 5.5 + rand() * 3.5, real: true })
}
const realCount = positions.length

// scatter synthetic fillers inside grass/park polygons, weighted by area
function polygonAreaM2(ring) {
  let sum = 0
  const pts = ring.map(([lon, lat]) => toLocal(lon, lat))
  for (let i = 0; i < pts.length - 1; i++) sum += pts[i].e * pts[i + 1].n - pts[i + 1].e * pts[i].n
  return Math.abs(sum) / 2
}
function pointInPolygon(e, n, ring) {
  const pts = ring.map(([lon, lat]) => toLocal(lon, lat))
  let inside = false
  for (let i = 0, j = pts.length - 1; i < pts.length; j = i++) {
    const xi = pts[i].e, yi = pts[i].n, xj = pts[j].e, yj = pts[j].n
    const intersect = yi > n !== yj > n && e < ((xj - xi) * (n - yi)) / (yj - yi) + xi
    if (intersect) inside = !inside
  }
  return inside
}

const polys = data.grass_polygons.map((g) => ({ ring: g.ring, area: polygonAreaM2(g.ring) }))
const totalArea = polys.reduce((s, p) => s + p.area, 0)
let syntheticCount = 0
if (totalArea > 0) {
  for (const poly of polys) {
    const wanted = Math.max(3, Math.round((poly.area / totalArea) * SYNTHETIC_TREE_BUDGET))
    const lons = poly.ring.map((p) => p[0])
    const lats = poly.ring.map((p) => p[1])
    const [minLon, maxLon, minLat, maxLat] = [Math.min(...lons), Math.max(...lons), Math.min(...lats), Math.max(...lats)]
    let placed = 0
    for (let attempt = 0; attempt < wanted * 60 && placed < wanted; attempt++) {
      const lon = minLon + rand() * (maxLon - minLon)
      const lat = minLat + rand() * (maxLat - minLat)
      const p = toLocal(lon, lat)
      if (!pointInPolygon(p.e, p.n, poly.ring)) continue
      if (positions.some((q) => Math.hypot(q.e - p.e, q.n - p.n) < MIN_SPACING_M)) continue
      positions.push({ e: p.e, n: p.n, h: 4.5 + rand() * 3.5, real: false })
      placed += 1
      syntheticCount += 1
    }
  }
}

// ---------- low-poly tree geometry (trunk + 3 foliage cones) ----------
const trunkPos = [], trunkNrm = [], trunkIdx = []
const leafPos = [], leafNrm = [], leafIdx = []

function addTrunk(H) {
  const base = trunkPos.length / 3
  const rB = 0.16 + H * 0.012
  const rT = rB * 0.62
  const hT = 0.42 * H
  const seg = 6
  for (let i = 0; i <= seg; i++) {
    const a = (i / seg) * Math.PI * 2
    const c = Math.cos(a), s = Math.sin(a)
    // base ring then top ring; normals slope slightly up for a tapered trunk
    trunkPos.push(c * rB, 0, s * rB, c * rT, hT, s * rT)
    const nl = Math.hypot(hT, rB - rT)
    trunkNrm.push(c * hT / nl, (rB - rT) / nl, s * hT / nl, c * hT / nl, (rB - rT) / nl, s * hT / nl)
  }
  for (let i = 0; i < seg; i++) {
    const b0 = base + i * 2
    trunkIdx.push(b0, b0 + 1, b0 + 2, b0 + 2, b0 + 1, b0 + 3)
  }
  return base
}

function addCone(baseY, radius, height, seg = 8) {
  const base = leafPos.length / 3
  const apexY = baseY + height
  for (let i = 0; i < seg; i++) {
    const a = (i / seg) * Math.PI * 2
    const c = Math.cos(a), s = Math.sin(a)
    leafPos.push(c * radius, baseY, s * radius)
    const nl = Math.hypot(height, radius)
    leafNrm.push(c * height / nl, radius / nl, s * height / nl)
  }
  leafPos.push(0, apexY, 0)
  leafNrm.push(0, 1, 0)
  const apex = base + seg
  for (let i = 0; i < seg; i++) {
    leafIdx.push(base + i, apex, base + ((i + 1) % seg))
  }
  return base
}

// Geometry is authored in glTF Y-up coords (x = east, y = up, z = -north);
// each tree is built at the origin then translated to its local ENU position.
for (const tree of positions) {
  const H = tree.h
  const tStart = trunkPos.length / 3
  addTrunk(H)
  const lStart = leafPos.length / 3
  for (const [r, y0, hh] of [
    [0.42, 0.32, 0.42],
    [0.33, 0.55, 0.34],
    [0.23, 0.76, 0.28],
  ]) addCone(y0 * H, r * H, hh * H)
  for (let i = tStart * 3; i < trunkPos.length; i += 3) {
    trunkPos[i] += tree.e
    trunkPos[i + 2] -= tree.n
  }
  for (let i = lStart * 3; i < leafPos.length; i += 3) {
    leafPos[i] += tree.e
    leafPos[i + 2] -= tree.n
  }
}

// ---------- pack into GLB ----------
function align4(n) { return (n + 3) & ~3 }

const chunks = []
let byteLength = 0
function pushBuffer(typedArray, target) {
  const bytes = Buffer.from(typedArray.buffer, typedArray.byteOffset, typedArray.byteLength)
  const offset = align4(byteLength)
  if (offset > byteLength) chunks.push(Buffer.alloc(offset - byteLength))
  byteLength = offset
  const viewIndex = target.length
  // glTF bufferView uses byteOffset / byteLength (not offset / length).
  target.push({ buffer: 0, byteOffset: byteLength, byteLength: bytes.length })
  chunks.push(bytes)
  byteLength += bytes.length
  return viewIndex
}

const bufferViews = []
const accessors = []

function addVec3(floats, withBounds) {
  const arr = new Float32Array(floats)
  const view = pushBuffer(arr, bufferViews)
  const acc = { bufferView: view, componentType: 5126, count: arr.length / 3, type: 'VEC3' }
  if (withBounds) {
    const min = [Infinity, Infinity, Infinity], max = [-Infinity, -Infinity, -Infinity]
    for (let i = 0; i < arr.length; i += 3)
      for (let k = 0; k < 3; k++) {
        if (arr[i + k] < min[k]) min[k] = arr[i + k]
        if (arr[i + k] > max[k]) max[k] = arr[i + k]
      }
    acc.min = min
    acc.max = max
  }
  accessors.push(acc)
  return accessors.length - 1
}
function addIndices(list) {
  const arr = new Uint32Array(list)
  const view = pushBuffer(arr, bufferViews)
  accessors.push({ bufferView: view, componentType: 5125, count: arr.length, type: 'SCALAR' })
  return accessors.length - 1
}

const trunkPosAcc = addVec3(trunkPos, true)
const trunkNrmAcc = addVec3(trunkNrm, false)
const trunkIdxAcc = addIndices(trunkIdx)
const leafPosAcc = addVec3(leafPos, true)
const leafNrmAcc = addVec3(leafNrm, false)
const leafIdxAcc = addIndices(leafIdx)

const gltf = {
  asset: { version: '2.0', generator: 'labs generate-trees-glb.mjs' },
  scene: 0,
  scenes: [{ nodes: [0] }],
  nodes: [{ mesh: 0 }],
  meshes: [{
    primitives: [
      { attributes: { POSITION: trunkPosAcc, NORMAL: trunkNrmAcc }, indices: trunkIdxAcc, material: 0 },
      { attributes: { POSITION: leafPosAcc, NORMAL: leafNrmAcc }, indices: leafIdxAcc, material: 1 },
    ],
  }],
  materials: [
    { name: 'trunk', pbrMetallicRoughness: { baseColorFactor: [0.43, 0.29, 0.17, 1], metallicFactor: 0, roughnessFactor: 1 } },
    { name: 'foliage', pbrMetallicRoughness: { baseColorFactor: [0.16, 0.42, 0.18, 1], metallicFactor: 0, roughnessFactor: 1 } },
  ],
  accessors,
  bufferViews,
  buffers: [{ byteLength: align4(byteLength) }],
}

const jsonBytes = Buffer.from(JSON.stringify(gltf), 'utf8')
const jsonPadded = Buffer.concat([jsonBytes, Buffer.alloc(align4(jsonBytes.length) - jsonBytes.length, 0x20)])
const binPadded = Buffer.concat(chunks)
const binWithPad = Buffer.concat([binPadded, Buffer.alloc(align4(binPadded.length) - binPadded.length)])

const header = Buffer.alloc(12)
header.writeUInt32LE(0x46546c67, 0) // 'glTF'
header.writeUInt32LE(2, 4)
header.writeUInt32LE(12 + 8 + jsonPadded.length + 8 + binWithPad.length, 8)

const jsonHeader = Buffer.alloc(8)
jsonHeader.writeUInt32LE(jsonPadded.length, 0)
jsonHeader.writeUInt32LE(0x4e4f534a, 4) // 'JSON'
const binHeader = Buffer.alloc(8)
binHeader.writeUInt32LE(binWithPad.length, 0)
binHeader.writeUInt32LE(0x004e4942, 4) // 'BIN'

const glb = Buffer.concat([header, jsonHeader, jsonPadded, binHeader, binWithPad])
const outPath = resolve(root, 'frontend/public/models/trees-ingolstadt.glb')
mkdirSync(dirname(outPath), { recursive: true })
writeFileSync(outPath, glb)

console.log(JSON.stringify({
  anchor: ANCHOR,
  realTrees: realCount,
  syntheticTrees: syntheticCount,
  totalTrees: positions.length,
  trunkVertices: trunkPos.length / 3,
  foliageVertices: leafPos.length / 3,
  triangles: (trunkIdx.length + leafIdx.length) / 3,
  glbBytes: statSync(outPath).size,
}))
