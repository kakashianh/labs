import assert from 'node:assert/strict'
import test from 'node:test'
import {
  ecefToGeodetic,
  enuToFixedFrame,
  geodeticToEcef,
  lod3ModelMatrix,
  lod3PointToEcef,
  transformPoint,
  type Lod3Anchor,
  type Vec3,
} from './lod3-transform.ts'

// Anchor seeded for the pilot building 5e372bf2-7abd-4ecc-b830-e64101a69f3f
// (backend building_model_assets.model_transform.anchor).
const PILOT: Lod3Anchor = {
  lon: 11.42390087,
  lat: 48.76113805,
  e: 678129.483,
  n: 5403736.633,
  ground_z: 367.001,
}

function toEnu(origin: Vec3, lonDeg: number, latDeg: number, p: Vec3): Vec3 {
  const dx = p[0] - origin[0]
  const dy = p[1] - origin[1]
  const dz = p[2] - origin[2]
  const lon = (lonDeg * Math.PI) / 180
  const lat = (latDeg * Math.PI) / 180
  const east = -Math.sin(lon) * dx + Math.cos(lon) * dy
  const north = -Math.sin(lat) * Math.cos(lon) * dx - Math.sin(lat) * Math.sin(lon) * dy + Math.cos(lat) * dz
  const up = Math.cos(lat) * Math.cos(lon) * dx + Math.cos(lat) * Math.sin(lon) * dy + Math.sin(lat) * dz
  return [east, north, up]
}

test('geodeticToEcef matches WGS84 reference points', () => {
  const equator = geodeticToEcef(0, 0, 0)
  assert.ok(Math.abs(equator[0] - 6378137) < 1e-6)
  assert.ok(Math.abs(equator[1]) < 1e-6)
  assert.ok(Math.abs(equator[2]) < 1e-6)

  const pole = geodeticToEcef(0, 90, 0)
  assert.ok(Math.abs(pole[0]) < 1e-6)
  assert.ok(Math.abs(pole[2] - 6378137 * (1 - 1 / 298.257223563)) < 1e-6)

  const withHeight = geodeticToEcef(0, 0, 500)
  assert.ok(Math.abs(withHeight[0] - (6378137 + 500)) < 1e-6)
})

test('ecefToGeodetic round-trips geodeticToEcef', () => {
  const p = geodeticToEcef(PILOT.lon, PILOT.lat, 412.5)
  const g = ecefToGeodetic(p[0], p[1], p[2])
  assert.ok(Math.abs(g.lon - PILOT.lon) < 1e-10)
  assert.ok(Math.abs(g.lat - PILOT.lat) < 1e-10)
  assert.ok(Math.abs(g.height - 412.5) < 1e-6)
})

test('enuToFixedFrame is an orthonormal right-handed frame at the origin', () => {
  const m = enuToFixedFrame(PILOT.lon, PILOT.lat, 0)
  const east: Vec3 = [m[0], m[1], m[2]]
  const north: Vec3 = [m[4], m[5], m[6]]
  const up: Vec3 = [m[8], m[9], m[10]]
  for (const v of [east, north, up]) {
    assert.ok(Math.abs(Math.hypot(...v) - 1) < 1e-12)
  }
  const dot = (a: Vec3, b: Vec3) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
  assert.ok(Math.abs(dot(east, north)) < 1e-12)
  assert.ok(Math.abs(dot(east, up)) < 1e-12)
  assert.ok(Math.abs(dot(north, up)) < 1e-12)
  // east x north = up
  const cross: Vec3 = [
    east[1] * north[2] - east[2] * north[1],
    east[2] * north[0] - east[0] * north[2],
    east[0] * north[1] - east[1] * north[0],
  ]
  assert.ok(dot(cross, up) > 0.999999999)
  // origin column = geodetic point on the ellipsoid
  const o = geodeticToEcef(PILOT.lon, PILOT.lat, 0)
  assert.ok(Math.abs(m[12] - o[0]) < 1e-6)
  assert.ok(Math.abs(m[13] - o[1]) < 1e-6)
  assert.ok(Math.abs(m[14] - o[2]) < 1e-6)
})

test('anchor vertex lands at the anchor lon/lat on the ellipsoid (height 0)', () => {
  const p = lod3PointToEcef(PILOT, PILOT.e, PILOT.n, PILOT.ground_z)
  const g = ecefToGeodetic(p[0], p[1], p[2])
  // lon/lat of the anchor come from the UTM->WGS84 conversion of (e, n);
  // they must agree with the ENU placement to well under 1 cm.
  const origin = geodeticToEcef(PILOT.lon, PILOT.lat, 0)
  const local = toEnu(origin, PILOT.lon, PILOT.lat, p)
  assert.ok(Math.abs(local[0]) < 0.01, `east offset ${local[0]} m`)
  assert.ok(Math.abs(local[1]) < 0.01, `north offset ${local[1]} m`)
  assert.ok(Math.abs(local[2]) < 0.01, `height offset ${local[2]} m`)
  assert.ok(Math.abs(g.lon - PILOT.lon) < 1e-7)
  assert.ok(Math.abs(g.lat - PILOT.lat) < 1e-7)
  assert.ok(Math.abs(g.height) < 0.01)
})

test('raw UTM vertex offsets map to the same ENU offsets (metres, no rotation/scale)', () => {
  const origin = geodeticToEcef(PILOT.lon, PILOT.lat, 0)
  // 3 m east, 4 m north, 5 m above ground.
  const p = lod3PointToEcef(PILOT, PILOT.e + 3, PILOT.n + 4, PILOT.ground_z + 5)
  const local = toEnu(origin, PILOT.lon, PILOT.lat, p)
  assert.ok(Math.abs(local[0] - 3) < 0.001, `east offset ${local[0]} m`)
  assert.ok(Math.abs(local[1] - 4) < 0.001, `north offset ${local[1]} m`)
  assert.ok(Math.abs(local[2] - 5) < 0.001, `height offset ${local[2]} m`)

  // A building 12 m tall and 250 m north of the anchor keeps its size.
  const top = lod3PointToEcef(PILOT, PILOT.e, PILOT.n + 250, PILOT.ground_z + 12)
  const topLocal = toEnu(origin, PILOT.lon, PILOT.lat, top)
  assert.ok(Math.abs(topLocal[1] - 250) < 0.05, `north offset ${topLocal[1]} m`)
  // Earth curvature over 250 m is ~5 mm; allow 1 cm.
  assert.ok(Math.abs(topLocal[2] - 12) < 0.01, `height offset ${topLocal[2]} m`)
})

test('lod3PointToEcef is modelMatrix applied to (-n, e, z) (node matrix + axis correction)', () => {
  const m = lod3ModelMatrix(PILOT)
  const z = PILOT.ground_z + 7
  const fromMatrix = transformPoint(m, [-PILOT.n, PILOT.e, z])
  const direct = lod3PointToEcef(PILOT, PILOT.e, PILOT.n, z)
  for (let i = 0; i < 3; i++) {
    assert.ok(Math.abs(fromMatrix[i] - direct[i]) < 1e-6)
  }
})

test('lod3ModelMatrix is column-major with the ENU basis in the first 3 columns', () => {
  const m = lod3ModelMatrix(PILOT)
  const enu = enuToFixedFrame(PILOT.lon, PILOT.lat, 0)
  // Rotation columns = ENU * Q^-1. Q^-1 has columns (0,-1,0), (1,0,0), (0,0,1),
  // so model x maps to -north, model y to east, model z to up.
  assert.ok(Math.abs(m[0] + enu[4]) < 1e-9)
  assert.ok(Math.abs(m[1] + enu[5]) < 1e-9)
  assert.ok(Math.abs(m[2] + enu[6]) < 1e-9)
  assert.ok(Math.abs(m[4] - enu[0]) < 1e-9)
  assert.ok(Math.abs(m[5] - enu[1]) < 1e-9)
  assert.ok(Math.abs(m[6] - enu[2]) < 1e-9)
  assert.ok(Math.abs(m[8] - enu[8]) < 1e-9)
  assert.ok(Math.abs(m[9] - enu[9]) < 1e-9)
  assert.ok(Math.abs(m[10] - enu[10]) < 1e-9)
  assert.ok(m[3] === 0 && m[7] === 0 && m[11] === 0 && m[15] === 1)
})
