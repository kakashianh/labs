# P3-01B — Conversion trial (pilot 4018212)

Trial artifacts, CHƯA validated chính thức (validation checklist P3-01B/E):

- `lod3_building_4018212.city.json` — CityJSON 2.0 từ citygml-tools to-cityjson
  (1 Building + 5 BuildingInstallation, 37 semantic surfaces, 1021 vertices).
  Đây là sidecar semantic cho GLB (cjio glb export gộp mesh, semantics nằm ở
  cấu trúc node/mesh; mapping gml_id surface ↔ tri cần xác minh ở P3-01D).
- `lod3_building_4018212.glb` — 211 KB, 2444 triangles, 10 materials, 6 nodes.
  Toạ độ đỉnh còn ở EPSG:25832; định vị WGS84/ECEF làm ở P3-01D qua matrix.
- `lod3_building_4018212.obj` — bản Obj để kiểm tra bằng viewer.

Pipeline: scripts/gis/convert_pilot_gltf.sh (citygml-tools v2.5.0 subset →
to-cityjson → cjio export; cjio cần module `triangle` để tam giác hoá).
Nguồn: data/lod3/inventory.md (checksum f0ae3e90…), license CC BY-SA 4.0 —
attribution bắt buộc khi phân phối asset dẫn xuất.
