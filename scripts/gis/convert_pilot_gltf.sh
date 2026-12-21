#!/usr/bin/env bash
# P3-01B: convert one TUM LOD3 pilot building to CityJSON + GLB/OBJ (trial).
# Reproducible pipeline: citygml-tools subset -> to-cityjson -> cjio export.
# Requires Docker; reads/writes build/lod3/.
set -Eeuo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
LOD3="$ROOT_DIR/build/lod3"
TOOLS="$LOD3/tools"
SRC_GML="$LOD3/lod3_building_models.gml"
GML_ID="${1:-4018212}"

die() { echo "ERROR: $*" >&2; exit 1; }

[[ -s "$SRC_GML" ]] || die "Missing $SRC_GML (see data/lod3/inventory.md for the download URL)."
[[ -x "$TOOLS/citygml-tools-2.5.0/citygml-tools" ]] || die "citygml-tools not installed. Download https://github.com/citygml4j/citygml-tools/releases/download/v2.5.0/citygml-tools-2.5.0.zip into $TOOLS and unzip."

WD="$(cygpath -m "$LOD3")"

MSYS_NO_PATHCONV=1 docker run --rm -v "$WD:/w" -w /w eclipse-temurin:17-jre-jammy sh -c "
  mkdir -p pilot
  tools/citygml-tools-2.5.0/citygml-tools subset -o pilot --id '$GML_ID' lod3_building_models.gml
  tools/citygml-tools-2.5.0/citygml-tools to-cityjson pilot/lod3_building_models.gml
  mv pilot/lod3_building_models.json pilot/lod3_building_${GML_ID}.city.json
  mv pilot/lod3_building_models.gml pilot/lod3_building_${GML_ID}.gml
"

MSYS_NO_PATHCONV=1 docker run --rm -v "$WD:/w" -w /w python:3.11-slim sh -c "
  pip install -q cjio triangle
  cjio pilot/lod3_building_${GML_ID}.city.json export glb pilot/lod3_building_${GML_ID}.glb
  cjio pilot/lod3_building_${GML_ID}.city.json export obj pilot/lod3_building_${GML_ID}.obj
"

ls -la "$LOD3/pilot/" | grep "$GML_ID"
echo "Done. GLB/OBJ giữ toạ độ EPSG:25832 (matrix trong GLB); việc đặt vào WGS84/ECEF làm ở P3-01D."
