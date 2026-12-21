#!/usr/bin/env node
/**
 * P3-01B: extract building footprints (GroundSurface polygons) from the TUM
 * LOD3 CityGML dataset in UTM 32N, then reproject to WGS84.
 *
 * Step 1 (this file, step=extract): parse GML -> build/lod3/lod3_footprints_utm.geojson
 *   (each feature: gml_id, measuredHeight, dataAvailable, MultiPolygon in EPSG:25832 2D)
 * Step 2 (step=reproject): pipe all vertices through gdaltransform in a Docker
 *   container (EPSG:25832 -> EPSG:4326) and write build/lod3/lod3_footprints_wgs84.geojson.
 *
 * Notes:
 * - GroundSurface is used as the footprint proxy (CityGML lod0MultiSurface not
 *   consistently present in this dataset). Holes are ignored (limitation, recorded).
 * - The whole GML file is loaded as one string (45 MB) — acceptable for this size.
 */
'use strict';

const fs = require('fs');
const path = require('path');
const { execFileSync } = require('child_process');

const ROOT = path.join(__dirname, '..', '..');
const GML = path.join(ROOT, 'build', 'lod3', 'lod3_building_models.gml');
const OUT_UTM = path.join(ROOT, 'build', 'lod3', 'lod3_footprints_utm.geojson');
const OUT_WGS = path.join(ROOT, 'build', 'lod3', 'lod3_footprints_wgs84.geojson');

const step = process.argv[2] || 'extract';

function extract() {
  const xml = fs.readFileSync(GML, 'utf8');
  const features = [];
  let noGround = 0;
  for (const b of xml.matchAll(/<bldg:Building[\s\S]*?<\/bldg:Building>/g)) {
    const body = b[0];
    const gmlId = (body.match(/gml:id="([^"]+)"/) || [])[1];
    if (!gmlId) continue;
    const height = (() => {
      const m = body.match(/<bldg:measuredHeight[^>]*>([\d.]+)</);
      return m ? parseFloat(m[1]) : null;
    })();
    const dataAvailable = (() => {
      const m = body.match(/<gen:stringAttribute name="dataAvailable">\s*<gen:value>([^<]+)</)
        || body.match(/<gen:stringAttribute name="DataAvailable">\s*<gen:value>([^<]+)</);
      return m ? m[1] : null;
    })();
    const polygons = [];
    for (const gs of body.matchAll(/<bldg:GroundSurface[\s\S]*?<\/bldg:GroundSurface>/g)) {
      for (const pl of gs[0].matchAll(/<gml:posList([^>]*)>([\s\S]*?)<\/gml:posList>/g)) {
        const dimAttr = (pl[1].match(/srsDimension="(\d+)"/) || [])[1];
        const nums = pl[2].trim().split(/\s+/).map(Number);
        // posList có thể kế thừa srsDimension="3" từ MultiSurface cha; nếu không
        // khai báo và không chia hết cho 3 mà chia hết cho 2 thì coi là 2D.
        let dim = dimAttr ? parseInt(dimAttr, 10) : 3;
        if (!dimAttr) {
          if (nums.length % 3 !== 0 && nums.length % 2 === 0) dim = 2;
          else if (nums.length % 3 !== 0) throw new Error(`posList ambiguity in ${gmlId}: ${nums.length} values`);
        }
        const ring = [];
        for (let i = 0; i + dim - 1 < nums.length; i += dim) ring.push([nums[i], nums[i + 1]]);
        if (ring.length >= 4) {
          const closed = ring[0][0] === ring[ring.length - 1][0] && ring[0][1] === ring[ring.length - 1][1];
          if (!closed) ring.push([...ring[0]]);
          polygons.push(ring);
        }
      }
    }
    if (polygons.length === 0) {
      noGround++;
      continue;
    }
    features.push({
      type: 'Feature',
      properties: { gml_id: gmlId, measuredHeight: height, dataAvailable, groundSurfaceCount: polygons.length },
      geometry: { type: 'MultiPolygon', coordinates: polygons.map((r) => [r]) },
    });
  }
  const fc = { type: 'FeatureCollection', name: 'lod3_footprints_utm', features };
  fs.writeFileSync(OUT_UTM, JSON.stringify(fc));
  console.log(JSON.stringify({ buildings: features.length, withoutGroundSurface: noGround }));
}

function reproject() {
  // gdaltransform reads "x y" lines and echoes transformed pairs in order.
  const fc = JSON.parse(fs.readFileSync(OUT_UTM, 'utf8'));
  const points = [];
  for (const f of fc.features) {
    for (const poly of f.geometry.coordinates) for (const ring of poly) for (const p of ring) points.push(p);
  }
  const input = points.map((p) => `${p[0]} ${p[1]}`).join('\n') + '\n';
  const wd = path.dirname(GML);
  const out = execFileSync(
    'docker',
    ['run', '--rm', '-i', '-v', `${wd}:/data`, 'ghcr.io/osgeo/gdal:ubuntu-small-3.10.3',
     'gdaltransform', '-s_srs', 'EPSG:25832', '-t_srs', 'EPSG:4326'],
    { input, encoding: 'utf8', maxBuffer: 256 * 1024 * 1024 },
  );
  const lines = out.trim().split('\n').map((l) => l.trim().split(/\s+/).map(Number));
  if (lines.length !== points.length) throw new Error(`transformed ${lines.length} of ${points.length} points`);
  let k = 0;
  for (const f of fc.features) {
    for (const poly of f.geometry.coordinates) for (const ring of poly) {
      for (const p of ring) {
        p[0] = lines[k][0];
        p[1] = lines[k][1];
        k++;
      }
    }
  }
  fc.name = 'lod3_footprints_wgs84';
  fs.writeFileSync(OUT_WGS, JSON.stringify(fc));
  console.log(JSON.stringify({ features: fc.features.length, vertices: points.length }));
}

if (step === 'extract') extract();
else if (step === 'reproject') reproject();
else throw new Error(`unknown step: ${step}`);
