# P3-01B — Mapping audit: TUM LOD3 models ↔ OSM buildings

**Ngày:** 2026-12-08 · Tool: `scripts/gis/extract_lod3_footprints.js` + `scripts/gis/map_lod3_to_osm.js` · Engine: PostGIS (Neon, schema `p301` ephemeral — đã DROP sau khi chạy)

## Phương pháp

1. Footprint mỗi model = các **GroundSurface** polygon trong CityGML (55/59 model có GroundSurface; 4 model thiếu → không tham gia mapping, ghi unresolved).
2. Reproject EPSG:25832 → EPSG:4326 bằng `gdaltransform` (GDAL container) — xác nhận khớp envelope đã tính ở P3-01A.
3. IoU = ST_Area(ST_Intersection)/ST_Area(ST_Union) sau `ST_Transform(...,25832)` (diện tích mét).
4. Ngưỡng tạm thời (sẽ hiệu chỉnh lại sau khi đối chiếu thủ công ≥1 mẫu): **mapped ≥ 0.55**, ambiguous 0.30–0.55, unresolved < 0.30.
5. Geometry model **invalid** được xử lý bằng `ST_MakeValid` cho mục đích mapping (6/55) — các model này vẫn phải qua preflight riêng ở bước conversion.

## Kết quả

| Chỉ số | Giá trị |
| --- | --- |
| Models tham gia mapping | 55 |
| OSM buildings trong AOI | 387 |
| Cặp có chồng lấn | 93 |
| **mapped** (best IoU ≥ 0.55) | **27** |
| ambiguous (0.30–0.55) | 15 |
| unresolved (< 0.30 hoặc không có GroundSurface) | 13 |
| mapped với IoU ≥ 0.7 | 18 |
| Model geometry invalid (cần ST_MakeValid) | 6 |
| OSM building bị nhiều model match (cần tách part/relation khi chốt) | 6 trường hợp (ví dụ `way/179135923` ← 6 model) |

Best-match đầy đủ: `mapping_best.csv`; toàn bộ cặp: `mapping_pairs.csv`; validity từng model: `validity.csv`.

## Pilot selection (6 công trình, đều one-to-one, không xung đột multi-match)

| # | CityGML gml_id | dataAvailable | OSM building_id | IoU |
| --- | --- | --- | --- | --- |
| 1 | `UUID_b7042412-f37d-48a0-b9bc-478f2dbba01c` | **Sufficient** | `way/188584316` | 0.7450 |
| 2 | `4018212` | — | `way/184065664` | 0.9639 |
| 3 | `0000000` | NotSufficient | `way/102818929` | 0.9502 |
| 4 | `4018206` | — | `way/184065645` | 0.9158 |
| 5 | `4018270` | — | `way/173915494` | 0.9140 |
| 6 | `4018216` | — | `way/188584408` | 0.9076 |

Ghi chú: trường `dataAvailable` chỉ có trên 29/59 building nguồn (Sufficient ×18 toàn dataset, trong AOI chỉ 1 model Sufficient match được). Pilot không chọn theo Sufficient alone vì quá ít — IoU + one-to-one là tiêu chí chính; `known_limitations` sẽ ghi dataAvailable của từng asset.

## Hạn chế đã biết (chuyển vào known_limitations per asset sau này)

- Footprint model = GroundSurface, **bỏ qua holes** (sân trong); 4 model không có GroundSurface.
- 6 model geometry invalid nguồn (TopologyException — khớp cảnh báo ~70% valid của nguồn).
- OSM building lớn có thể gồm nhiều TUM model (6 trường hợp multi-match) — khi gán asset theo `buildings.id` phải xử lý theo part hoặc chọn model đại diện, cấm 1-n mập mờ.
- Mapping IoU chưa đối chiếu thủ công sample nào — ngưỡng 0.55/0.30 là provisional.

## Việc kế tiếp (P3-01B còn lại)

1. Đối chiếu thủ công ≥1 cặp pilot (визуально) để chốt ngưỡng IoU.
2. Thử conversion CityGML → glTF trên 1 pilot (citygml-tools/cjio/Blender — chốt công cụ).
3. Bảo toàn semantics (Wall/Window/Door gml_id mapping sidecar) khi convert.
