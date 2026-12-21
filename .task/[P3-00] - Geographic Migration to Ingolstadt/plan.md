# [P3-00] - Geographic Migration to Ingolstadt (rev 2 — demo AOI nhỏ)

> **Rev 2, 2026-12-08** — sửa theo yêu cầu người dùng:
> 1. Repo được pull mới, chưa có source data lớn và chưa start stack: mọi số liệu đếm từ DB cũ **không còn trên máy này**.
> 2. Study area mới là **một khu vực nhỏ trong Ingolstadt** đủ để demo GIS LOD3, tối ưu dung lượng tải về (demo only).
> 3. Data Bến Thành nằm trên **máy khác** → **không migrate, không backup** trong task này; bản thân repo vẫn giữ `data/sample` Bến Thành như tham chiếu lịch sử.

## 1. Mục tiêu và quyết định

Thay study area vận hành từ Bến Thành (TP.HCM) sang **một AOI demo nhỏ trong Ingolstadt (Đức)**, khởi tạo PostgreSQL/PostGIS volume mới hoàn toàn. Không mang theo dữ liệu Bến Thành.

Đã được người dùng duyệt:
- Database mới chỉ chứa AOI demo Ingolstadt; không giữ hai region song song.
- AOI nhỏ, nằm trong vùng TUM LOD3 công bố (~11.40–11.47°E, 48.76–48.79°N), quy mô demo (~0.25–1 km²); không suy ra toàn Ingolstadt có LOD3.
- Bến Thành ở máy khác: **không migrate, không backup, không đụng tới** trong P3-00.
- Population và simulation nhập/khởi tạo lại từ 0 cho AOI mới.
- SIR, infection pressure, risk classification và hotspot formulas không thay đổi.
- P3-00 là task migration độc lập; P3-01 chỉ tích hợp LOD3 sau khi base GIS/building IDs được nghiệm thu.

## 2. Phạm vi

**In scope:** inventory repo/environment; chốt AOI demo và base GIS source (tải gọn); tạo volume PostgreSQL mới; chạy migrations hiện hành; import AOI Ingolstadt; cập nhật scripts/config/fixtures/docs; nhập population thủ công (cohort nhỏ); tạo simulation demo mới; chuẩn bị rollback.

**Out of scope:**
- Migrate/backup dữ liệu Bến Thành (ở máy khác, không truy cập được).
- CityGML/LOD3 import, GLB/3D Tiles, semantic picking (P3-01).
- Thay đổi thuật toán SIR.
- Xoá/prune volume hoặc file `data/sample` cũ.
- Full-city Ingolstadt import (chỉ demo AOI nhỏ).

## 3. Nguyên tắc dữ liệu

- AOI demo: chọn cửa sổ nhỏ **bên trong** coverage TUM LOD3 (11.40–11.47°E, 48.76–48.79°N), ưu tiên phố cổ Ingolstadt (xung quanh 48.763°N, 11.425°E) vì mật độ building cao, phù hợp demo; ranh giới AOI là **rectangle/quadrangle tự định nghĩa, có tọa độ ghi trong manifest** (giống cách làm của sample Bến Thành, không phải ranh giới hành chính).
- Base GIS và LOD3 asset là hai lớp độc lập. P3-00 chỉ tạo building footprints/identity; mapping CityGML TUM sang building IDs làm ở P3-01.
- Tải dữ liệu **theo bbox AOI** (Overpass) thay vì pbf toàn quốc/tỉnh — tiết kiệm data, phù hợp demo.
- Lưu CRS gốc (EPSG:4326), nguồn, ngày tải, license (ODbL), checksum, và conversion metadata trong manifest.
- Không giả định ID OSM và CityGML/TUM giống nhau. Không tái sử dụng UUID building Bến Thành.
- Population là input thủ công; không suy từ footprint, số tầng, OSM tags hay model kiến trúc.
- Không có simulation history Bến Thành nào cần chuyển.

## 4. Repository inventory (đã kiểm tra thực tế 2026-12-08)

| Thành phần | Trạng thái thực tế | Hành động |
| --- | --- | --- |
| `data/sample/processed/hcm_boundary.geojson` + `hcm_buildings.geojson` (431 buildings) | Tồn tại, đã commit | **Giữ nguyên** làm tham chiếu lịch sử; đánh dấu deprecated trong README |
| `data/sample/README.md`, `metadata.md`, `quality-summary.md` | Tồn tại | Cập nhật ghi chú "deprecated — Bến Thành ở máy khác; P3-00 dùng data/ingolstadt" |
| `vietnam-latest.osm.pbf` | Không có trên máy | **Bỏ khỏi pipeline mới**; script nhận AOI bbox + Overpass |
| `scripts/gis/prepare_osm_data.sh` | Hardcode HCMC/vietnam pbf | Sửa: nhận `AOI_*` config (bbox, tên), fetch Overpass, output `data/ingolstadt/` |
| `scripts/gis/import_sample_to_postgis.sh` + `sql/kan14_*.sql` | Có, hardcode tên file HCMC | Sửa: nhận manifest path; xác thực target DB; chỉ import DB fresh |
| `.github/workflows/kan-6-prepare-osm.yml`, `kan-14-postgis-import.yml` | Dùng fixtures HCMC + vietnam pbf | Cập nhật: fixtures Ingolstadt nhỏ, DB test ephemeral |
| `docker-compose.yml` | Đã sửa (rev 1 Neon) | **Sửa lại**: thêm service `postgres` (postgis/postgis:17-3.5) mount volume mới; giữ tuỳ chọn DATABASE_URL (Neon) như đường thay thế |
| README/GIS docs | Vẫn mô tả Bến Thành | Cập nhật study area, setup, import, attribution |
| Frontend `CesiumViewer.tsx` camera default | Đang là **Hà Nội** (105.8342, 21.0278, 8000) — không phải HCMC | Cập nhật camera/extent về AOI Ingolstadt |
| `frontend/src/services/gis-data.test.ts` | Fixtures bbox Bến Thành (106.69x, 10.76x) | Cập nhật assertions về AOI mới |
| Backend `db/migrations/20261112000000_create_postgis_regions_and_buildings.sql` | Tạo bảng regions/buildings, không seed Bến Thành | Không đổi (schema giữ nguyên) |
| Backend runtime hardcode Bến Thành | Không phát hiện hardcode region/bbox trong `src/db/*.rs`, `config.rs` | Chỉ cần xác nhận lại khi test |
| Docker volumes máy này | `protein3d_postgres_data`, `protein3d-ppi-deepfri_pgdata`, `protein3d_minio_data`, `protein3d-ppi-deepfri_*` | **Không liên quan GIS** (DB dự án protein cũ). Không đụng, không xóa, không mount lại |

**Phát hiện quan trọng:** trên máy này **không tồn tại** PostgreSQL/PostGIS container hoặc volume nào chứa data Bến Thành (đã `\dt` cả 2 postgres container cũ — đều là bảng dự án protein). Nguồn dữ liệu Bến Thành duy nhất trong repo là file GeoJSON đã commit. Vì vậy phase "backup Bến Thành" không có gì để dump — rút gọn thành bước "bảo toàn trạng thái": giữ nguyên file + git tag.

## 5. Kế hoạch triển khai

### P3-00A — Repository và environment inventory ✅ (đã thực hiện 2026-12-08)
- [x] Xác nhận branch `project/3D-map-medical`, HEAD `55a4e1d`, working tree có thay đổi compose/env (đã ghi nhận).
- [x] Inventory GIS files, scripts, workflows, frontend defaults, backend config (bảng trên).
- [x] Tìm reference Bến Thành/HCMC/Vietnam: chỉ nằm ở `data/sample`, `scripts/gis`, 2 workflows, README/docs — không có runtime hardcode region ở backend.
- [x] Docker thực tế: 2 project compose cũ (`protein3d`, `protein3d-ppi-deepfri`), 2 postgres container đều **Exited**, không có DB GIS.
- [x] Ghi nhận: không có migration history GIS nào trên máy; source data lớn chưa tải (fresh pull).

### P3-00B — Chốt nguồn và chuẩn hóa base GIS (AOI demo)
- [ ] Chốt AOI demo: rectangle ~0.5×0.5 km trong phố cổ Ingolstadt, nằm trọn trong cửa sổ TUM LOD3; ghi tọa độ 4 góc.
- [ ] Ranh giới tham chiếu: đã tải boundary hành chính Ingolstadt (OSM relation 62381, qua polygons.openstreetmap.fr, MultiPolygon EPSG:4326) làm **tham chiếu** (không import làm region chính — region chính là AOI tự định nghĩa).
- [ ] Tải buildings bằng Overpass theo bbox AOI (way["building"] + relation["building"], `out geom`); lưu raw + URL + timestamp.
- [ ] Chuẩn hóa geometry (MultiPolygon EPSG:4326), external ID `way/<id>`/`relation/<id>`, properties theo schema sample (building_id, osm_type, osm_id, osm_way_id, name, building).
- [ ] Preflight: geometry validity, duplicate IDs, bounds trong AOI, counts, null/empty geometry (dùng Node.js vì máy không có ogr/python).
- [ ] Outputs: `data/ingolstadt/processed/ingolstadt_aoi_boundary.geojson`, `ingolstadt_aoi_buildings.geojson`, `manifest.json` (nguồn, URL, timestamp, checksum, expected counts/extent). Không đụng `data/sample`.
- [ ] Chỉ import nếu số building demo đủ nghĩa (vài chục–vài trăm); nếu quá nhiều thì thu nhỏ AOI.
**Deliverable:** snapshot base GIS AOI demo + manifest tái tạo được.

### P3-00C — Bảo toàn trạng thái cũ (rút gọn)
- [x] Xác nhận: Bến Thành ở máy khác → **không backup/migrate trong task này**.
- [x] Xác nhận volume Docker trên máy này không chứa GIS data → không có gì cần dump.
- [ ] Tạo git tag `pre-p3-00-migration` trên HEAD hiện tại trước khi đổi code.
- [ ] Giữ nguyên `data/sample/**` (không xoá file).
- [ ] Không đụng volume `protein3d_*`, `protein3d-ppi-deepfri_*` (đã list tên thật ở mục 4).
**Gate:** không cần user duyệt backup nữa (không có backup); chỉ cần tag + giữ file.

### P3-00D — Tạo PostgreSQL volume Ingolstadt
- [x] Xác nhận Compose project thật = `labs` (tên thư mục), volume mới đặt tên tường minh `labs_postgres_data_ingolstadt`.
- [x] Cập nhật `docker-compose.yml`: service `postgres` (postgis/postgis:17-3.5) mount volume mới; backend dùng `POSTGRES_*` trỏ vào service này; `DATABASE_URL` (Neon) là tuỳ chọn thay thế.
- [ ] Tuyệt đối không dùng `docker compose down -v`, `docker volume prune`, `docker volume rm`.
- [ ] Start stack mới, chờ healthcheck postgres.
- [ ] Chạy SQLx migrations hiện hành trên database trống (backend tự chạy lúc startup; hoặc chạy riêng nếu cần).
- [ ] Xác nhận PostGIS, schema, indexes, migration history (`_sqlx_migrations`).
- [ ] Xác nhận backend kết nối đúng DB/volume mới (log + API /healthz nếu có).
**Deliverable:** PostgreSQL Ingolstadt độc lập, đã migrate.

### P3-00E — Import và nghiệm thu GIS
- [ ] Nạp boundary/buildings vào staging (verify trước theo manifest).
- [ ] Import vào database Ingolstadt trong transaction, region code ví dụ `ING-AOI-01`.
- [ ] Xác nhận **không có** record Bến Thành trong DB mới (check external_id prefix `way/…` vs tenant cũ, extent trong AOI).
- [ ] Kiểm tra counts/extent/CRS/geometry validity/duplicate IDs/FK/spatial indexes khớp manifest.
- [ ] Kiểm tra API regions/buildings và Cesium render với camera mặc định mới.
- [ ] Cập nhật fixtures/tests/docs theo inventory P3-00A.
- [ ] Chạy `cargo test` (backend) + test frontend liên quan sau thay đổi; lưu log vào `build/ingolstadt/`.
**Deliverable:** base GIS AOI demo được import, API/map đọc đúng.

### P3-00F — Population, simulation và application cutover (demo nhỏ)
- [ ] Chọn cohort building demo (một phần AOI, ví dụ 20–50 building).
- [ ] Nhập population thủ công theo building ID mới, ghi nguồn nhập liệu vào manifest/README (số liệu giả định cho demo, đánh dấu rõ).
- [ ] Tạo simulation run mới; không có history cũ nào để copy.
- [ ] Kiểm tra SIR/risk/hotspot bằng công thức hiện hành (không đổi code engine).
- [ ] Đổi app default sang Ingolstadt sau khi các gate trước đạt (frontend camera/extent).
- [ ] Cập nhật README + local setup/import guide.
**Deliverable:** AOI Ingolstadt demo là study area mặc định.

### P3-00G — Rollback và đóng task
- [ ] Tài liệu hóa cách dừng stack Ingolstadt (`docker compose stop postgres backend`) và cách quay lại trạng thái cũ (git checkout tag, khôi phục compose cũ nếu cần).
- [ ] Không có volume cũ để restore — rollback = **git-level** (tag `pre-p3-00-migration`) vì dữ liệu Bến Thành vốn không ở máy này.
- [ ] Giữ volume Ingolstadt cho tới khi user duyệt xoá bằng tác vụ riêng.
- [ ] Lưu volume/container names, checksums, manifest, import report, migration version vào `data/ingolstadt/` + `build/ingolstadt/`.
- [ ] Chỉ tick checklist khi có log/artifact/bằng chứng.

## 6. Safety gates

1. AOI demo phải nằm trọn trong cửa sổ TUM LOD3 công bố; tọa độ ghi trong manifest trước khi tải buildings.
2. Tên volume/container/project lấy từ Docker/compose thực tế (`labs`, `labs_postgres_data_ingolstadt`), không đoán.
3. Không mount/chạm volume `protein3d_*` hay `protein3d-ppi-deepfri_*` (thuộc project cũ khác).
4. Importer chỉ ghi vào DB fresh Ingolstadt sau khi xác thực target (check migration history trống + không có bảng regions cũ).
5. Không chạy `docker compose down --volumes`, `docker volume prune`, `docker volume rm`.
6. Không xoá/sửa file `data/sample/**`.

## 7. Tiêu chí nghiệm thu

- [ ] AOI demo có manifest: nguồn, URL, timestamp, checksum, CRS, license, expected counts/extent.
- [ ] Geometry hợp lệ, external IDs ổn định, counts/extent khớp manifest.
- [ ] Volume `labs_postgres_data_ingolstadt` tồn tại riêng; DB chạy migrations + PostGIS.
- [ ] Database mới chỉ chứa AOI Ingolstadt; 0 record Bến Thành.
- [ ] Building IDs mới; population nhập thủ công (cohort nhỏ, có provenance); simulation run mới.
- [ ] API/backend/Cesium hiển thị AOI Ingolstadt; SIR/risk/hotspot không đổi.
- [ ] Có rollback instructions (git tag + compose docs); volume cũ không bị đụng.

## 8. Rủi ro

| Rủi ro | Biện pháp |
| --- | --- |
| Overpass công cộng quá tải (đã gặp 502/504 ngày 2026-12-08) | Backoff đa mirror; dự phòng OSM API map call theo bbox; AOI nhỏ nên tải nhẹ |
| AOI quá lớn so với demo | Kiểm counts trước import; thu nhỏ AOI nếu > ~500 buildings |
| Sai CRS/extent | Manifest, preflight, extent checks |
| OSM identity thay đổi | Lưu external identity + source snapshot + timestamp |
| Nhầm volume/container | Đã inventory tên thật; không đụng project cũ |
| Population thiếu căn cứ | Nhập thủ công cohort nhỏ, ghi provenance rõ là demo data |
| Hỏng SIR logic | Giữ nguyên engine/formulas; chỉ thay spatial data/config |
| Confusion với hướng Neon trước đó | Compose mặc định local volume Ingolstadt; Neon chỉ là tuỳ chọn thay thế được ghi chú rõ |

## 9. Dependencies và nguyên tắc
- P3-00 là prerequisite cho P3-01 integration vào building IDs AOI Ingolstadt.
- Khảo sát TUM song song ở mức nghiên cứu được; không gắn model vào DB trước khi base GIS/building identity được nghiệm thu.
- Không thay đổi SIR engine hoặc Phase 2 formulas.
- Inventory trước, sửa sau; không đoán Docker names; không suy population; không tick TODO nếu chưa có bằng chứng.
- Tiết kiệm data: mọi tải về theo bbox AOI, không pbf quốc gia/tỉnh.
