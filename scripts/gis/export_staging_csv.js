#!/usr/bin/env node
/**
 * P3-00E: export the processed Ingolstadt AOI GeoJSON into CSV files ready for
 * psql \copy into staging tables (p300_stage_regions / p300_stage_buildings).
 * Geometry travels as WKT; the staging SQL converts it with ST_GeomFromText.
 * Stdlib only.
 */
'use strict';

const fs = require('fs');
const path = require('path');

const ROOT = path.join(__dirname, '..', '..');
const PROC = path.join(ROOT, 'data', 'ingolstadt', 'processed');
const OUT = path.join(ROOT, 'build', 'ingolstadt');

function ringToWktCoords(ring) {
  return ring.map((c) => `${c[0]} ${c[1]}`).join(',');
}

function multiPolygonToWkt(coordinates) {
  // MultiPolygon: (((x y, ...), hole...), poly2...)
  return (
    'MULTIPOLYGON(' +
    coordinates
      .map((polygon) => '(' + polygon.map(ringToWktCoords).map((r) => `(${r})`).join(',') + ')')
      .join(',') +
    ')'
  );
}

function csvField(value) {
  if (value === null || value === undefined) return '';
  const s = String(value);
  if (/[",\n\r]/.test(s)) return '"' + s.replace(/"/g, '""') + '"';
  return s;
}

function main() {
  const boundary = JSON.parse(fs.readFileSync(path.join(PROC, 'ingolstadt_aoi_boundary.geojson'), 'utf8'));
  const buildings = JSON.parse(fs.readFileSync(path.join(PROC, 'ingolstadt_aoi_buildings.geojson'), 'utf8'));

  const regionRows = boundary.features.map((f) => {
    const p = f.properties;
    return [
      p.name,
      p.area_note,
      p.boundary_method,
      p.source_reference,
      multiPolygonToWkt(f.geometry.coordinates),
    ].map(csvField).join(',');
  });
  fs.writeFileSync(path.join(OUT, 'stage_regions.csv'), regionRows.join('\n') + '\n');

  const buildingRows = buildings.features.map((f) => {
    const p = f.properties;
    return [
      p.building_id,
      p.osm_type,
      p.osm_id,
      p.osm_way_id,
      p.name,
      p.building,
      multiPolygonToWkt(f.geometry.coordinates),
    ].map(csvField).join(',');
  });
  fs.writeFileSync(path.join(OUT, 'stage_buildings.csv'), buildingRows.join('\n') + '\n');
  console.log(`regions rows: ${regionRows.length}, buildings rows: ${buildingRows.length}`);
}

main();
