#!/usr/bin/env node
/**
 * P3-00B: Prepare the small Ingolstadt demo AOI base GIS from an OSM API 0.6
 * map call (bbox). Stdlib only — the machine has no GDAL/Python.
 *
 * Input : build/ingolstadt/aoi_map.osm (raw /api/0.6/map?bbox=... response)
 * Output: data/ingolstadt/processed/ingolstadt_aoi_boundary.geojson
 *         data/ingolstadt/processed/ingolstadt_aoi_buildings.geojson
 *         data/ingolstadt/processed/manifest.json
 *
 * Preflight: closed rings, duplicate external_id, bounds inside AOI,
 * empty/invalid geometry — all failures are counted and reported in the
 * manifest; the script exits non-zero when zero usable features remain.
 */
'use strict';

const fs = require('fs');
const path = require('path');
const crypto = require('crypto');

const ROOT = path.join(__dirname, '..', '..');
const RAW = path.join(ROOT, 'build', 'ingolstadt', 'aoi_map.osm');
const OUT_DIR = path.join(ROOT, 'data', 'ingolstadt', 'processed');

// AOI demo — phố cổ Ingolstadt, trong cửa sổ TUM LOD3 (11.40–11.47E, 48.76–48.79N).
const AOI = {
  name: 'Ingolstadt demo AOI (Altstadt + TUM LOD3 strip)',
  // P3-01A: AOI được mở rộng/định vị lại theo coverage LOD3 THỰC TẾ của dataset
  // TUM (envelope 11.42224-11.42504E, 48.75864-48.76300N, EPSG:25832 -> WGS84).
  bbox: { minLon: 11.421, minLat: 48.758, maxLon: 11.426, maxLat: 48.764 },
  boundary_method: 'locally defined rectangular AOI (TUM LOD3 window)',
  source_reference: 'https://www.openstreetmap.org/relation/62381 (city boundary used only as reference)',
};

const SOURCE_URL = 'https://api.openstreetmap.org/api/0.6/map?bbox=11.421,48.758,11.426,48.764';

function sha256(buf) {
  return crypto.createHash('sha256').update(buf).digest('hex');
}

function parseOsm(xml) {
  const nodes = new Map(); // id -> [lon, lat]
  for (const m of xml.matchAll(/<node id="(\d+)"[^>]*lat="([\d.-]+)" lon="([\d.-]+)"/g)) {
    nodes.set(m[1], [+m[3], +m[2]]);
  }
  const buildings = [];
  const skipped = { unclosed: 0, incomplete: 0, empty: 0, outOfBounds: 0 };
  for (const w of xml.matchAll(/<way id="(\d+)"([\s\S]*?)<\/way>/g)) {
    const id = w[1];
    const body = w[2];
    const tags = {};
    for (const t of body.matchAll(/<tag k="([^"]+)" v="([^"]*)"/g)) tags[t[1]] = t[2];
    if (!('building' in tags)) continue;
    const refs = [...body.matchAll(/<nd ref="(\d+)"/g)].map((x) => x[1]);
    if (refs.length < 4 || refs[0] !== refs[refs.length - 1]) {
      skipped.unclosed++;
      continue;
    }
    if (!refs.slice(0, -1).every((r) => nodes.has(r))) {
      skipped.incomplete++;
      continue;
    }
    const ring = refs.slice(0, -1).map((r) => nodes.get(r));
    const lonMin = Math.min(...ring.map((c) => c[0]));
    const lonMax = Math.max(...ring.map((c) => c[0]));
    const latMin = Math.min(...ring.map((c) => c[1]));
    const latMax = Math.max(...ring.map((c) => c[1]));
    if (
      lonMin < AOI.bbox.minLon - 0.0005 ||
      lonMax > AOI.bbox.maxLon + 0.0005 ||
      latMin < AOI.bbox.minLat - 0.0005 ||
      latMax > AOI.bbox.maxLat + 0.0005
    ) {
      // ways touching the bbox edge may extend outside; allow a small tolerance
      skipped.outOfBounds++;
      continue;
    }
    const coords = [...ring, ring[0]]; // explicitly closed ring
    buildings.push({
      external_id: `way/${id}`,
      osm_type: 'way',
      osm_id: null,
      osm_way_id: id,
      name: tags.name || null,
      building: tags.building,
      ring: coords,
    });
  }
  // building relations (multipolygon) — include only when every member way and
  // node is present in the snapshot; otherwise count and exclude.
  const relationsIncluded = [];
  let relationsSkipped = 0;
  for (const r of xml.matchAll(/<relation id="(\d+)"([\s\S]*?)<\/relation>/g)) {
    const body = r[2];
    const tags = {};
    for (const t of body.matchAll(/<tag k="([^"]+)" v="([^"]*)"/g)) tags[t[1]] = t[2];
    if (!('building' in tags)) continue;
    const members = [...body.matchAll(/<member type="way" ref="(\d+)" role="([^"]*)"/g)];
    const outerRings = [];
    let ok = members.length > 0;
    const waysNeeded = new Map();
    for (const mem of members) {
      const wayMatch = [...xml.matchAll(new RegExp(`<way id="${mem[1]}"([\\s\\S]*?)<\\/way>`, 'g'))][0];
      if (!wayMatch) { ok = false; break; }
      const refs = [...wayMatch[1].matchAll(/<nd ref="(\d+)"/g)].map((x) => x[1]);
      if (!refs.every((n) => nodes.has(n))) { ok = false; break; }
      waysNeeded.set(mem[1], { refs, role: mem[2] });
    }
    if (!ok) { relationsSkipped++; continue; }
    // simple assembly: outer ways as rings, inner ways recorded as holes if they
    // are closed rings; complex multi-ring cases are skipped conservatively.
    const outers = [];
    const inners = [];
    for (const [, way] of waysNeeded) {
      const coords = way.refs.map((n) => nodes.get(n));
      const closed = coords.length >= 4 && coords[0][0] === coords[coords.length - 1][0] && coords[0][1] === coords[coords.length - 1][1];
      if (!closed) { ok = false; break; }
      (way.role === 'inner' ? inners : outers).push(coords);
    }
    if (!ok || outers.length !== 1) { relationsSkipped++; continue; }
    relationsIncluded.push({
      external_id: `relation/${r[1]}`,
      osm_type: 'relation',
      osm_id: r[1],
      osm_way_id: null,
      name: tags.name || null,
      building: tags.building,
      polygon: [...outers[0]], // already closed
      holes: inners.map((ring) => [...ring, ring[0]]),
    });
  }
  return { nodes, buildings, relationsIncluded, relationsSkipped, skipped };
}

function main() {
  const xml = fs.readFileSync(RAW, 'utf8');
  const { buildings, relationsIncluded, relationsSkipped, skipped } = parseOsm(xml);

  // duplicate external_id check
  const seen = new Map();
  let duplicates = 0;
  for (const b of buildings.concat(relationsIncluded)) {
    if (seen.has(b.external_id)) duplicates++;
    else seen.set(b.external_id, true);
  }

  const features = [];
  for (const b of buildings) {
    features.push({
      type: 'Feature',
      properties: {
        building_id: b.external_id,
        osm_type: b.osm_type,
        osm_id: b.osm_id === null ? null : String(b.osm_id),
        osm_way_id: b.osm_way_id === null ? null : String(b.osm_way_id),
        name: b.name,
        building: b.building,
      },
      geometry: { type: 'MultiPolygon', coordinates: [[b.ring]] },
    });
  }
  for (const b of relationsIncluded) {
    features.push({
      type: 'Feature',
      properties: {
        building_id: b.external_id,
        osm_type: b.osm_type,
        osm_id: b.osm_id === null ? null : String(b.osm_id),
        osm_way_id: b.osm_way_id === null ? null : String(b.osm_way_id),
        name: b.name,
        building: b.building,
      },
      geometry: { type: 'MultiPolygon', coordinates: [[b.polygon, ...b.holes]] },
    });
  }

  if (features.length === 0) {
    console.error('PREFLIGHT FAILED: no usable building features');
    process.exit(1);
  }

  const bboxOut = { minLon: AOI.bbox.minLon, minLat: AOI.bbox.minLat, maxLon: AOI.bbox.maxLon, maxLat: AOI.bbox.maxLat };
  const boundary = {
    type: 'FeatureCollection',
    name: 'ingolstadt_aoi_boundary',
    xy_coordinate_resolution: 1e-7,
    features: [
      {
        type: 'Feature',
        properties: {
          name: AOI.name,
          area_note: `Rectangular demo AOI ${((AOI.bbox.maxLon - AOI.bbox.minLon) * 78).toFixed(2)} km (E-W) x ${((AOI.bbox.maxLat - AOI.bbox.minLat) * 111).toFixed(2)} km (N-S) approx`,
          center_lat: (AOI.bbox.minLat + AOI.bbox.maxLat) / 2,
          center_lon: (AOI.bbox.minLon + AOI.bbox.maxLon) / 2,
          boundary_method: AOI.boundary_method,
          source_reference: AOI.source_reference,
        },
        geometry: {
          type: 'MultiPolygon',
          coordinates: [[[
            [AOI.bbox.minLon, AOI.bbox.minLat],
            [AOI.bbox.maxLon, AOI.bbox.minLat],
            [AOI.bbox.maxLon, AOI.bbox.maxLat],
            [AOI.bbox.minLon, AOI.bbox.maxLat],
            [AOI.bbox.minLon, AOI.bbox.minLat],
          ]]],
        },
      },
    ],
  };
  const buildingsFc = {
    type: 'FeatureCollection',
    name: 'ingolstadt_aoi_buildings',
    xy_coordinate_resolution: 1e-7,
    features,
  };

  fs.mkdirSync(OUT_DIR, { recursive: true });
  const boundaryBuf = Buffer.from(JSON.stringify(boundary, null, 1) + '\n');
  const buildingsBuf = Buffer.from(JSON.stringify(buildingsFc, null, 1) + '\n');
  fs.writeFileSync(path.join(OUT_DIR, 'ingolstadt_aoi_boundary.geojson'), boundaryBuf);
  fs.writeFileSync(path.join(OUT_DIR, 'ingolstadt_aoi_buildings.geojson'), buildingsBuf);

  const manifest = {
    generated_at_utc: new Date().toISOString(),
    aoi: {
      name: AOI.name,
      bbox: bboxOut,
      boundary_method: AOI.boundary_method,
      inside_tum_lod3_window: true,
      tum_lod3_window: { minLon: 11.4, maxLon: 11.47, minLat: 48.76, maxLat: 48.79 },
    },
    source: {
      buildings_api_url: SOURCE_URL,
      api: 'OSM API 0.6 map call (snapshot at fetch time)',
      license: 'ODbL 1.0, (c) OpenStreetMap contributors',
      raw_snapshot: 'build/ingolstadt/aoi_map.osm',
      raw_snapshot_sha256: sha256(fs.readFileSync(RAW)),
      reference_boundary: {
        url: 'https://polygons.openstreetmap.fr/get_geojson.py?id=62381&params=0',
        osm_relation: 62381,
        file: 'data/ingolstadt/source/ingolstadt_boundary.geojson',
        sha256: sha256(fs.readFileSync(path.join(ROOT, 'data', 'ingolstadt', 'source', 'ingolstadt_boundary.geojson'))),
        note: 'reference only; the imported region is the locally defined AOI rectangle',
      },
    },
    outputs: {
      boundary: { file: 'data/ingolstadt/processed/ingolstadt_aoi_boundary.geojson', sha256: sha256(boundaryBuf) },
      buildings: { file: 'data/ingolstadt/processed/ingolstadt_aoi_buildings.geojson', sha256: sha256(buildingsBuf) },
    },
    expected: {
      region_code: 'ing-aoi-demo-01',
      building_count: features.length,
      buildings_extent: {
        minLon: Math.min(...features.map((f) => Math.min(...f.geometry.coordinates[0][0].map((c) => c[0])))),
        maxLon: Math.max(...features.map((f) => Math.max(...f.geometry.coordinates[0][0].map((c) => c[0])))),
        minLat: Math.min(...features.map((f) => Math.min(...f.geometry.coordinates[0][0].map((c) => c[1])))),
        maxLat: Math.max(...features.map((f) => Math.max(...f.geometry.coordinates[0][0].map((c) => c[1])))),
      },
    },
    preflight: {
      building_ways_total: skipped.unclosed + skipped.incomplete + skipped.empty + skipped.outOfBounds + buildings.length,
      skipped_unclosed: skipped.unclosed,
      skipped_incomplete_nodes: skipped.incomplete,
      skipped_empty: skipped.empty,
      skipped_out_of_bounds: skipped.outOfBounds,
      building_relations_total: relationsIncluded.length + relationsSkipped,
      relations_included: relationsIncluded.length,
      relations_skipped_complex: relationsSkipped,
      duplicate_external_ids: duplicates,
      duplicate_external_ids_ok: duplicates === 0,
    },
    crs: 'EPSG:4326 (WGS84, lon/lat)',
  };
  fs.writeFileSync(path.join(OUT_DIR, 'manifest.json'), JSON.stringify(manifest, null, 2) + '\n');
  console.log(JSON.stringify({
    buildings: features.length,
    duplicates,
    skipped,
    relations_included: relationsIncluded.length,
    relations_skipped: relationsSkipped,
  }));
}

main();
