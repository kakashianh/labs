#!/usr/bin/env node
/**
 * P3-01B: map the TUM LOD3 model footprints to the AOI OSM buildings using
 * PostGIS IoU (ST_Intersection / ST_Union after ST_Transform to EPSG:25832 so
 * areas are metric). Runs against DATABASE_URL (.env) through a throwaway
 * postgres:17-alpine container; staging lives in schema `p301`, dropped after.
 *
 * Outputs (build/lod3/):
 *   mapping_pairs.csv   — every model×osm pair with overlap (audit trail)
 *   mapping_best.csv    — best OSM match per model with match decision
 *   mapping_summary.csv — counts
 *   validity.csv        — ST_IsValid + reason per model footprint
 */
'use strict';

const fs = require('fs');
const path = require('path');
const { execFileSync } = require('child_process');

const ROOT = path.join(__dirname, '..', '..');
const MODELS = path.join(ROOT, 'build', 'lod3', 'lod3_footprints_wgs84.geojson');
const OSM = path.join(ROOT, 'data', 'ingolstadt', 'processed', 'ingolstadt_aoi_buildings.geojson');
const OUT_DIR = path.join(ROOT, 'build', 'lod3');

const IOU_MAPPED = 0.55; // provisional; revisit after manual sample comparison
const IOU_AMBIGUOUS = 0.30;

function databaseUrl() {
  if (process.env.DATABASE_URL) return process.env.DATABASE_URL;
  const envFile = fs.readFileSync(path.join(ROOT, '.env'), 'utf8');
  const m = envFile.match(/^DATABASE_URL=(.+)$/m);
  if (!m) throw new Error('DATABASE_URL not found');
  return m[1].trim();
}

function csvField(v) {
  if (v === null || v === undefined) return '';
  const s = String(v);
  return /[",\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
}

function multiPolygonToWkt(coordinates) {
  return 'MULTIPOLYGON(' + coordinates
    .map((polygon) => '(' + polygon.map((ring) => '(' + ring.map((c) => `${c[0]} ${c[1]}`).join(',') + ')').join(',') + ')')
    .join(',') + ')';
}

function main() {
  const db = databaseUrl();
  const models = JSON.parse(fs.readFileSync(MODELS, 'utf8'));
  const osm = JSON.parse(fs.readFileSync(OSM, 'utf8'));

  const modelsCsv = models.features
    .map((f) => [f.properties.gml_id, f.properties.measuredHeight ?? '', f.properties.dataAvailable ?? '',
      multiPolygonToWkt(f.geometry.coordinates)].map(csvField).join(','))
    .join('\n');
  const osmCsv = osm.features
    .map((f) => [f.properties.building_id, multiPolygonToWkt(f.geometry.coordinates)].map(csvField).join(','))
    .join('\n');

  fs.writeFileSync(path.join(OUT_DIR, 'stage_p301_models.csv'), modelsCsv + '\n');
  fs.writeFileSync(path.join(OUT_DIR, 'stage_p301_osm.csv'), osmCsv + '\n');

  const sql = `\\set ON_ERROR_STOP on
DROP SCHEMA IF EXISTS p301 CASCADE;
CREATE SCHEMA p301;
CREATE TABLE p301.models_raw (gml_id text, measured_height text, data_available text, wkt text);
CREATE TABLE p301.osm_raw (building_id text, wkt text);
\\copy p301.models_raw FROM '/out/stage_p301_models.csv' WITH (FORMAT csv)
\\copy p301.osm_raw FROM '/out/stage_p301_osm.csv' WITH (FORMAT csv)
CREATE TABLE p301.models AS SELECT gml_id, NULLIF(measured_height,'')::numeric AS measured_height, data_available, ST_Multi(ST_GeomFromText(wkt,4326)) AS geom FROM p301.models_raw;
CREATE TABLE p301.osm AS SELECT building_id, ST_Multi(ST_GeomFromText(wkt,4326)) AS geom FROM p301.osm_raw;
ANALYZE p301.models; ANALYZE p301.osm;

CREATE TABLE p301.models_fixed AS
SELECT gml_id, measured_height, data_available,
       CASE WHEN ST_IsValid(geom) THEN geom ELSE ST_MakeValid(geom) END AS geom
FROM p301.models;

CREATE TABLE p301.pairs AS
SELECT m.gml_id, m.data_available, o.building_id,
       ST_Area(ST_Intersection(ST_Transform(m.geom,25832), ST_Transform(o.geom,25832))) AS inter,
       ST_Area(ST_Union(ST_Transform(m.geom,25832), ST_Transform(o.geom,25832))) AS uni
FROM p301.models_fixed m JOIN p301.osm o ON ST_Intersects(m.geom, o.geom);

\\pset format unaligned
\\pset tuples_only on
\\o /out/mapping_pairs.csv
SELECT gml_id, COALESCE(data_available,''), building_id,
       round(inter::numeric,1), round(uni::numeric,1),
       round((inter/NULLIF(uni,0))::numeric,4)
FROM p301.pairs ORDER BY gml_id, inter/NULLIF(uni,0) DESC;

\\o /out/mapping_best.csv
SELECT p.gml_id, COALESCE(p.data_available,''), p.building_id, round((p.inter/p.uni)::numeric,4),
       CASE WHEN p.inter/p.uni >= ${IOU_MAPPED} THEN 'mapped'
            WHEN p.inter/p.uni >= ${IOU_AMBIGUOUS} THEN 'ambiguous'
            ELSE 'unresolved' END
FROM p301.pairs p
JOIN (SELECT gml_id, MAX(inter/NULLIF(uni,0)) AS best_iou FROM p301.pairs GROUP BY gml_id) b
  ON b.gml_id = p.gml_id AND p.inter/NULLIF(p.uni,0) = b.best_iou
ORDER BY (p.inter/p.uni) DESC;

\\o /out/mapping_summary.csv
SELECT (SELECT count(*) FROM p301.models) AS models,
       (SELECT count(*) FROM p301.osm) AS osm_buildings,
       (SELECT count(*) FROM p301.pairs) AS intersecting_pairs;

\\o /out/validity.csv
SELECT gml_id, (NOT ST_IsValid(geom)) AS was_invalid, COALESCE(ST_IsValidReason(geom),'valid')
FROM p301.models ORDER BY gml_id;

\\o
DROP SCHEMA p301 CASCADE;
`;

  execFileSync('docker', [
    'run', '--rm', '-i', '-v', `${OUT_DIR}:/out`, 'postgres:17-alpine',
    'psql', '-X', '-q', '-v', 'ON_ERROR_STOP=1', db,
  ], { input: sql, encoding: 'utf8', maxBuffer: 256 * 1024 * 1024 });

  for (const f of ['mapping_pairs.csv', 'mapping_best.csv', 'mapping_summary.csv', 'validity.csv']) {
    const p = path.join(OUT_DIR, f);
    console.log(f, fs.existsSync(p) ? fs.statSync(p).size + ' bytes' : 'MISSING');
  }
}

main();
