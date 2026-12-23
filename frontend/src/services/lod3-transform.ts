/**
 * P3-01D/P3-01E: pure math for placing LOD3 GLB models on the WGS84 globe.
 *
 * The pilot GLB keeps absolute EPSG:25832 UTM coordinates (X=east, Y=north,
 * Z=up = ellipsoidal/orthometric height). Its glTF node matrix converts to
 * Y-up: (e, n, z) -> (e, z, -n). Cesium then applies its own axis correction
 * (x, y, z) -> (y, z, x) on top of the modelMatrix, so the local point that
 * reaches the modelMatrix is (-n, e, z).
 *
 * Chain: raw vertex (e, n, z)
 *   -> node matrix  (e, z, -n)
 *   -> axisCorr     (z, -n, e)   [Cesium: (x, y, z) -> (y, z, x)]
 *   -> (-n, e, z)
 *   -> modelMatrix = ENU(anchor.lon, anchor.lat, 0) * T(-e0, -n0, -z0) * Q^-1
 *      with Q^-1: (x, y, z) -> (y, -x, z)
 *   -> ENU local = (e - e0, n - n0, z - z0) -> ECEF.
 *
 * The -ground_z shift puts the model base on the ellipsoid (height 0) to match
 * the flat ellipsoid globe used by the demo, where footprints are clamped to
 * the ground. It is only correct while the viewer has no real terrain.
 *
 * No Cesium import: this module runs under `node --experimental-strip-types
 * --test` without a browser.
 */

export interface Lod3Anchor {
  lon: number
  lat: number
  e: number
  n: number
  ground_z: number
}

export type Vec3 = [number, number, number]

const WGS84_A = 6378137
const WGS84_F = 1 / 298.257223563
const WGS84_E2 = WGS84_F * (2 - WGS84_F)
const DEG = Math.PI / 180

/** Ellipsoidal point (degrees, metres above ellipsoid) -> ECEF metres. */
export function geodeticToEcef(lonDeg: number, latDeg: number, height: number): Vec3 {
  const lon = lonDeg * DEG
  const lat = latDeg * DEG
  const sinLat = Math.sin(lat)
  const cosLat = Math.cos(lat)
  const n = WGS84_A / Math.sqrt(1 - WGS84_E2 * sinLat * sinLat)
  return [
    (n + height) * cosLat * Math.cos(lon),
    (n + height) * cosLat * Math.sin(lon),
    (n * (1 - WGS84_E2) + height) * sinLat,
  ]
}

/** ECEF metres -> ellipsoidal point (degrees, metres above ellipsoid). */
export function ecefToGeodetic(x: number, y: number, z: number): { lon: number; lat: number; height: number } {
  const a = WGS84_A
  const b = a * (1 - WGS84_F)
  const ep2 = (a * a - b * b) / (b * b)
  const p = Math.hypot(x, y)
  const lon = Math.atan2(y, x)
  if (p === 0) {
    const lat = z >= 0 ? 90 : -90
    return { lon: lon / DEG, lat, height: Math.abs(z) - b }
  }
  const theta = Math.atan2(z * a, p * b)
  const sinTheta = Math.sin(theta)
  const cosTheta = Math.cos(theta)
  const lat = Math.atan2(
    z + ep2 * b * sinTheta * sinTheta * sinTheta,
    p - WGS84_E2 * a * cosTheta * cosTheta * cosTheta,
  )
  const sinLat = Math.sin(lat)
  const n = a / Math.sqrt(1 - WGS84_E2 * sinLat * sinLat)
  const height = p / Math.cos(lat) - n
  return { lon: lon / DEG, lat: lat / DEG, height }
}

/** Multiply two 4x4 matrices stored column-major (Cesium convention). */
export function multiplyMat4(a: readonly number[], b: readonly number[]): number[] {
  const out = new Array<number>(16).fill(0)
  for (let col = 0; col < 4; col++) {
    for (let row = 0; row < 4; row++) {
      let sum = 0
      for (let k = 0; k < 4; k++) sum += a[k * 4 + row] * b[col * 4 + k]
      out[col * 4 + row] = sum
    }
  }
  return out
}

/** Apply a 4x4 column-major affine matrix to a point. */
export function transformPoint(m: readonly number[], p: Vec3): Vec3 {
  return [
    m[0] * p[0] + m[4] * p[1] + m[8] * p[2] + m[12],
    m[1] * p[0] + m[5] * p[1] + m[9] * p[2] + m[13],
    m[2] * p[0] + m[6] * p[1] + m[10] * p[2] + m[14],
  ]
}

/** East-North-Up local frame at a geodetic point, as a column-major 4x4. */
export function enuToFixedFrame(lonDeg: number, latDeg: number, height: number): number[] {
  const lon = lonDeg * DEG
  const lat = latDeg * DEG
  const sinLon = Math.sin(lon)
  const cosLon = Math.cos(lon)
  const sinLat = Math.sin(lat)
  const cosLat = Math.cos(lat)
  const o = geodeticToEcef(lonDeg, latDeg, height)
  return [
    -sinLon, cosLon, 0, 0,
    -sinLat * cosLon, -sinLat * sinLon, cosLat, 0,
    cosLat * cosLon, cosLat * sinLon, sinLat, 0,
    o[0], o[1], o[2], 1,
  ]
}

/**
 * modelMatrix for a LOD3 GLB (column-major, pass to
 * Cesium.Matrix4.fromColumnMajorArray). Places local (e-, n-, z-relative to
 * the anchor) into ECEF at anchor.lon/lat on the ellipsoid.
 */
export function lod3ModelMatrix(anchor: Lod3Anchor): number[] {
  const enu = enuToFixedFrame(anchor.lon, anchor.lat, 0)
  // Q^-1: (x, y, z) -> (y, -x, z), then translate the anchor to the origin.
  const local = [
    0, -1, 0, 0,
    1, 0, 0, 0,
    0, 0, 1, 0,
    -anchor.e, -anchor.n, -anchor.ground_z, 1,
  ]
  return multiplyMat4(enu, local)
}

/**
 * Where a raw GLB vertex (UTM e, n, elevation z) ends up in ECEF after the
 * glTF node matrix, Cesium axis correction and the modelMatrix.
 */
export function lod3PointToEcef(anchor: Lod3Anchor, e: number, n: number, z: number): Vec3 {
  return transformPoint(lod3ModelMatrix(anchor), [-n, e, z])
}
