# P3-01A — LOD3 data inventory & pilot source decision

**Ngày:** 2026-12-08 · Nguồn chính được chốt: **TUM LOD3 Road Space Models** (`savenow/lod3-road-space-models`), license **CC BY-SA 4.0** (building models) / CC BY-NC-SA 4.0 (road network — KHÔNG dùng phần road network cho project này vì NC).

## 1. Dataset TUM (kiểm kê thực tế, có checksum)

| Hạng mục | Giá trị kiểm chứng |
| --- | --- |
| Repo | https://github.com/savenow/lod3-road-space-models (branch `main`) |
| File nguồn đã tải | `models/building/lod3/combined/citygml/lod3_building_models.gml` |
| SHA-256 | `f0ae3e90d3edc973c15b0a682c4faa84eb68ec84dd395b1783efe04b2368b087` |
| Kích thước | 47,316,932 bytes (45.1 MB) |
| CityGML version | **2.0** (namespace `citygml/2.0`; repo cũng phát hành `__v3.gml` CityGML 3.0, 57.5 MB — chưa tải, chỉ ghi nhận) |
| CRS nguồn | **EPSG:25832** (ETRS89 / UTM zone 32N) — mọi `srsName` (4015 lần) |
| Envelope (EPSG:25832) | 678016.2–678206.688 E, 5403455.767–5403946.425 N, Z 36.45–390.46 m |
| Envelope quy đổi WGS84 | **11.42224–11.42504°E, 48.75864–48.76300°N** (conversion UTM32N→WGS84, công thức chuẩn; cần xác nhận lại bằng GDAL/pyproj ở P3-01B) |
| Số Building | **59** (khớp "over 50" của nguồn) |
| Semantic surfaces | WallSurface 2425 · RoofSurface 422 · GroundSurface 65 · ClosureSurface 12 · **Window 1075** · **Door 61** · BuildingInstallation 348 |
| Appearance | Có textures (`app:`) — thư mục `lod3_building_models_appearance/` nhiều file JPG nhỏ, **chưa tải** ở bước này (chỉ tải khi render cần) |
| LOD2 fallback | 4 tile `gml.gz` từ Cơ bản đồ Bavaria (CC BY 4.0) đã tải về `build/lod3/lod2/` (25 MB nén; ~53–115 MB mỗi file khi giải nén — chưa giải nén) |
| Lưu ý chất lượng | CityJSON.org ghi dataset này **70% buildings valid** sau chuyển đổi — preflight P3-01B phải tự kiểm validity, không tin mặc định |

## 2. Đối chiếu coverage với AOI — và quyết định đổi AOI

- Coverage **công bố** (catalog SAVeNoW): 11.3965–11.4659°E, 48.7580–48.7883°N.
- Coverage **thực tế** của 59 model: 11.42224–11.42504°E, 48.75864–48.76300°N — **dải hẹp hơn nhiều** so với cửa sổ công bố mà P3-00 dùng để chọn AOI.
- AOI cũ (11.418–11.423 × 48.760–48.765) **chỉ chồng lấn một góc nhỏ** với dải model thực tế.
- **Quyết định (theo đúng điều khoản P3-01A "chốt AOI theo vùng có dữ liệu thực tế"):** đổi AOI thành **11.421–11.426°E × 48.758–48.764°N** (~0.39 × 0.67 km) — chứa trọn dải TUM LOD3 và vẫn nằm trong khu phố cổ.

## 3. Tái import AOI mới (đã thực hiện, có bằng chứng)

- OSM API map call bbox mới → **387 buildings** (386 way + 1 relation), 0 duplicate, 0 ring lỗi, 0 vượt bbox; manifest + staging CSV regenerated (`data/ingolstadt/processed/manifest.json` mới).
- Neon: xoá dữ liệu demo cũ (392 buildings + 1 simulation run — data demo, có ghi nhận) rồi chạy `import_aoi_to_postgis.sh apply --yes` → **import OK: `ing-aoi-demo-01` với 387 buildings**, verify pass.
- API: `GET /api/v1/regions` trả region mới (name "Altstadt + TUM LOD3 strip").
- Population + simulation tái lập: cohort 30 building mới, population manual demo (8 + (i·7 mod 33), 1 infected/building) → simulation `5a637a2b-4b46-4624-812c-5b761e9eb512` **completed** (41 time steps, 1230 points).
- OSM 3D tags trong AOI mới (phục vụ LOD1/2 fallback): `building:levels` ×18, `roof:shape` ×12, `height` ×7, `heritage` ×5 — theo nguyên tắc plan, các tag này **không** đủ cho LOD3, chỉ dùng extrusion/LOD2.

## 4. Go/No-Go

**GO** — pilot LOD3 khả thi:
- 59 model LOD3 có openings/semantics thật, license cho phép derivative với Share-Alike + attribution.
- AOI mới chứa toàn bộ coverage model; việc mapping footprint OSM ↔ model là bước P3-01B (audit record, ngưỡng IoU).
- Disk footprint nhỏ: 45 MB GML + 25 MB LOD2 gz; chưa tải v3/textures/SketchUp (chỉ tải khi cần, đĩa còn ~61 GB trên D:).

## 5. Việc còn mở cho P3-01B (không làm trong bước này)

1. Parser CityGML đúng (srsDimension=3, posList 3 giá trị/điểm) — bản preview nhanh của lead dùng cặp 2D nên centroid per-building chưa đáng tin; bước B cần parser nghiêm túc (tự viết stream parser hoặc dùng citygml4j/cjio).
2. Chuyển EPSG:25832 → WGS84 bằng thư viện chuẩn (pyproj/GDAL) thay vì công thức tay.
3. Mapping 59 model ↔ building OSM (IoU footprint, audit unresolved).
4. Preflight validity từng model (70% valid theo nguồn third-party — phải tự đo).
5. Chọn 3–10 building pilot street-facing; tải textures + (nếu cần) SketchUp source.
6. Quyết định conversion pipeline CityGML → glTF (đề xuất: citygml-tools / cjio → CityJSON → glTF, hoặc Blender+CityIO; chốt sau khi thử trên 1 model).
