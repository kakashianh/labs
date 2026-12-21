#!/usr/bin/env bash
# P3-00E: validate/apply the Ingolstadt demo AOI base GIS into a PostGIS target
# given by DATABASE_URL (Neon or any PostgreSQL). Runs psql through a throwaway
# postgres:17-alpine container — no local postgres service is required.
#
# Usage: bash scripts/gis/import_aoi_to_postgis.sh <validate|apply> [--yes] [--allow-count-change]
set -Eeuo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT_DIR"

BOUNDARY_FILE="$ROOT_DIR/data/ingolstadt/processed/ingolstadt_aoi_boundary.geojson"
BUILDINGS_FILE="$ROOT_DIR/data/ingolstadt/processed/ingolstadt_aoi_buildings.geojson"
MANIFEST_FILE="$ROOT_DIR/data/ingolstadt/processed/manifest.json"
STAGE_REGIONS_CSV="$ROOT_DIR/build/ingolstadt/stage_regions.csv"
STAGE_BUILDINGS_CSV="$ROOT_DIR/build/ingolstadt/stage_buildings.csv"
PREFLIGHT_SQL="$ROOT_DIR/scripts/gis/sql/p300_preflight.sql"
IMPORT_SQL="$ROOT_DIR/scripts/gis/sql/p300_import.sql"
VERIFY_SQL="$ROOT_DIR/scripts/gis/sql/p300_verify.sql"
REGION_CODE="ing-aoi-demo-01"

MODE="${1:-}"
if [[ -z "$MODE" ]]; then
  echo "Usage: $0 <validate|apply> [--yes] [--allow-count-change]" >&2
  exit 2
fi
shift || true

AUTO_APPROVE=0
ALLOW_COUNT_CHANGE=0
for arg in "$@"; do
  case "$arg" in
    --yes) AUTO_APPROVE=1 ;;
    --allow-count-change) ALLOW_COUNT_CHANGE=1 ;;
    *) echo "Unknown argument: $arg" >&2; exit 2 ;;
  esac
done

if [[ "$MODE" != "validate" && "$MODE" != "apply" ]]; then
  echo "Mode must be 'validate' or 'apply'." >&2
  exit 2
fi

die() { echo "ERROR: $*" >&2; exit 1; }

for f in "$BOUNDARY_FILE" "$BUILDINGS_FILE" "$MANIFEST_FILE" "$STAGE_REGIONS_CSV" "$STAGE_BUILDINGS_CSV" \
         "$PREFLIGHT_SQL" "$IMPORT_SQL" "$VERIFY_SQL"; do
  [[ -s "$f" ]] || die "Missing input: $f"
done

# DATABASE_URL: từ môi trường hoặc .env ở root (không echo giá trị).
if [[ -z "${DATABASE_URL:-}" && -f "$ROOT_DIR/.env" ]]; then
  DATABASE_URL="$(grep -E '^DATABASE_URL=' "$ROOT_DIR/.env" | head -1 | cut -d= -f2- | tr -d '\r')"
fi
[[ -n "${DATABASE_URL:-}" ]] || die "DATABASE_URL is not set (env or .env)."
[[ "$DATABASE_URL" == postgresql* || "$DATABASE_URL" == postgres* ]] || die "DATABASE_URL must be a postgres:// URL."
case "$DATABASE_URL" in *sslmode=*) : ;; *) DATABASE_URL="${DATABASE_URL}?sslmode=require" ;; esac

EXPECTED_BUILDINGS="$(node -e 'console.log(JSON.parse(require("fs").readFileSync(process.argv[1],"utf8")).expected.building_count)' "$MANIFEST_FILE")"
[[ -n "$EXPECTED_BUILDINGS" ]] || die "Cannot read expected building_count from manifest."

PSQL_IMAGE="postgres:17-alpine"
run_psql() {  # stdin hoặc -c
  docker run --rm -i -e PGCONNECT_TIMEOUT=30 "$PSQL_IMAGE" psql -X -v ON_ERROR_STOP=1 "$DATABASE_URL" "$@"
}
run_scalar() {
  docker run --rm -i -e PGCONNECT_TIMEOUT=30 "$PSQL_IMAGE" psql -X -A -t -v ON_ERROR_STOP=1 "$DATABASE_URL" -c "$1" | tr -d '\r' | xargs
}

echo "== P3-00: target check =="
run_scalar "SELECT 1" >/dev/null || die "Cannot connect to the target PostGIS database."
[[ "$(run_scalar "SELECT extname FROM pg_extension WHERE extname='postgis'")" == "postgis" ]] \
  || die "PostGIS extension is not enabled on the target database."

echo "== P3-00: create staging tables and \copy the AOI snapshot =="
run_psql -c "DROP TABLE IF EXISTS public.p300_stage_regions, public.p300_stage_buildings;" \
  -c "CREATE TABLE public.p300_stage_regions (name text, area_note text, boundary_method text, source_reference text, wkt text, geom geometry(MultiPolygon,4326));" \
  -c "CREATE TABLE public.p300_stage_buildings (building_id text, osm_type text, osm_id bigint, osm_way_id bigint, name text, building text, wkt text, geom geometry(MultiPolygon,4326));"

cat "$STAGE_REGIONS_CSV" | docker run --rm -i "$PSQL_IMAGE" \
  psql -X -v ON_ERROR_STOP=1 "$DATABASE_URL" -c "\copy public.p300_stage_regions (name, area_note, boundary_method, source_reference, wkt) FROM STDIN WITH (FORMAT csv)" \
  && cat "$STAGE_BUILDINGS_CSV" | docker run --rm -i "$PSQL_IMAGE" \
  psql -X -v ON_ERROR_STOP=1 "$DATABASE_URL" -c "\copy public.p300_stage_buildings (building_id, osm_type, osm_id, osm_way_id, name, building, wkt) FROM STDIN WITH (FORMAT csv)"

run_psql -c "UPDATE public.p300_stage_regions SET geom = ST_GeomFromText(wkt, 4326) WHERE geom IS NULL AND wkt IS NOT NULL;" \
  -c "UPDATE public.p300_stage_buildings SET geom = ST_GeomFromText(wkt, 4326) WHERE geom IS NULL AND wkt IS NOT NULL;" \
  -c "ANALYZE public.p300_stage_regions; ANALYZE public.p300_stage_buildings;"

region_count="$(run_scalar "SELECT COUNT(*) FROM public.p300_stage_regions")"
building_count="$(run_scalar "SELECT COUNT(*) FROM public.p300_stage_buildings")"
[[ "$region_count" == "1" ]] || die "Expected exactly 1 staged region feature; found $region_count."
if [[ "$building_count" != "$EXPECTED_BUILDINGS" && "$ALLOW_COUNT_CHANGE" -ne 1 ]]; then
  die "Expected $EXPECTED_BUILDINGS buildings per manifest; found $building_count. Re-check the snapshot, then rerun with --allow-count-change only if approved."
fi
echo "Staged: regions=$region_count, buildings=$building_count (manifest expects $EXPECTED_BUILDINGS)"

echo "== P3-00: preflight validation =="
run_psql < "$PREFLIGHT_SQL" || die "Preflight failed."

if [[ "$MODE" == "validate" ]]; then
  cat <<EOF

Pre-import validation passed. Nothing was written to regions/buildings.
Review then run: bash scripts/gis/import_aoi_to_postgis.sh apply --yes
Region code: $REGION_CODE
EOF
  exit 0
fi

if [[ "$AUTO_APPROVE" -ne 1 ]]; then
  echo "This will upsert the Ingolstadt AOI data into public.regions/public.buildings."
  read -r -p "Type IMPORT to approve: " approval
  [[ "$approval" == "IMPORT" ]] || die "Import cancelled; no target rows were changed."
fi

echo "== P3-00: transactional import/upsert =="
run_psql < "$IMPORT_SQL" || die "Import failed (transaction rolled back)."

echo "== P3-00: post-import verification =="
run_psql < "$VERIFY_SQL" || die "Verification failed."

echo "Import OK: $REGION_CODE with $building_count buildings."
