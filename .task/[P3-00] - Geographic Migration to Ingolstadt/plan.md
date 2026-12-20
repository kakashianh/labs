# [P3-00] - Geographic Migration to Ingolstadt

## 1. Mục tiêu và quyết định

Thay study area vận hành từ Bến Thành (TP.HCM) sang Ingolstadt (Đức), khởi tạo PostgreSQL Docker volume mới và giữ nguyên volume/backup Bến Thành để rollback.

Đã được người dùng duyệt:
- Database vận hành mới chỉ có study area Ingolstadt; không giữ hai region song song.
- PostgreSQL volume Ingolstadt độc lập; không ghi đè, xóa hoặc prune volume cũ.
- Population và simulation phải nhập/khởi tạo lại.
- SIR, infection pressure, risk classification và hotspot formulas không thay đổi.
- P3-00 là task migration độc lập; P3-01 chỉ tích hợp LOD3 sau khi base GIS/building IDs được nghiệm thu.

## 2. Phạm vi

**In scope:** inventory repo/environment; chốt AOI và base GIS source; backup Bến Thành; tạo volume mới; migrate schema; import Ingolstadt; cập nhật scripts/config/fixtures/docs; nhập population thủ công; tạo simulation mới; chuẩn bị rollback.

**Out of scope:** CityGML/LOD3 import, GLB/3D Tiles, semantic picking (P3-01); thay đổi thuật toán SIR; xóa volume/backup cũ; cutover production chưa được phê duyệt riêng.

## 3. Nguyên tắc dữ liệu

- Chọn AOI dựa trên nguồn boundary/buildings có thể tái tạo và kiểm chứng. Đối với LOD3 pilot, ưu tiên vùng trong coverage TUM công bố khoảng 11.40–11.47°E, 48.76–48.79°N; không suy ra toàn Ingolstadt có LOD3.
- Base GIS và LOD3 asset là hai lớp độc lập. P3-00 chỉ tạo building footprints/identity; mapping CityGML TUM sang building IDs làm ở P3-01.
- Lưu CRS gốc, CRS đích, nguồn, ngày tải, license, checksum và conversion metadata.
- Không giả định ID OSM và CityGML/TUM giống nhau. Không tái sử dụng UUID building Bến Thành.
- Population là input thủ công; không suy từ footprint, số tầng, OSM tags hay model kiến trúc.
- Không chuyển simulation history Bến Thành sang building IDs mới.

## 4. Repository inventory

Các đường dẫn dưới đây là phạm vi cần tìm và xác minh, không khẳng định tất cả đều tồn tại:

| Thành phần dự kiến | Hành động |
| --- | --- |
| data/sample README/source README | Cập nhật study area, nguồn, license, CRS và snapshot |
| hcm_boundary.geojson / hcm_buildings.geojson | Thay bằng boundary/buildings Ingolstadt đã kiểm định |
| vietnam-latest.osm.pbf | Ngừng dùng; thay regional extract phù hợp |
| scripts/gis/prepare_osm_data.sh | Bỏ HCMC hardcode; nhận AOI/source config |
| scripts/gis/import_sample_to_postgis.sh | Nhận manifest; xác thực target DB; chỉ import fresh target |
| scripts/gis/sql preflight/import/verify | Kiểm tra AOI, CRS, geometry, identity, counts |
| .github/workflows PostGIS import | Dùng fixtures mới và DB test ephemeral |
| docker-compose.yml | Thêm volume Ingolstadt riêng; giữ volume cũ |
| README/GIS docs | Cập nhật study area, setup, import, attribution |
| Frontend map defaults/fixtures/tests | Cập nhật camera, extent, labels và assertions |
| Backend config/tests | Bỏ region/count/bbox hardcode Bến Thành khỏi runtime |

Không sửa migration đã chạy trên volume cũ chỉ để đổi seed/region. Database mới chạy migrations hiện hành từ đầu. Chỉ thêm migration nếu schema thực sự cần thay đổi.

## 5. Kế hoạch triển khai

### P3-00A — Repository và environment inventory
- [ ] Xác nhận branch/HEAD và working tree.
- [ ] Inventory chính xác GIS files, scripts, workflows, frontend defaults, backend config và fixtures.
- [ ] Tìm reference Bến Thành/HCMC/Vietnam; phân loại runtime, sample data, docs hay historical migration.
- [ ] Inventory Compose project, PostgreSQL container/image/version, database/user và volume names bằng lệnh read-only.
- [ ] Ghi migration history, region/building counts, extent và trạng thái volume.
**Deliverable:** inventory report; chưa thay đổi volume hoặc dữ liệu.

### P3-00B — Chốt nguồn và chuẩn hóa base GIS
- [ ] Chọn AOI Ingolstadt và ghi rõ coverage/lý do.
- [ ] Chốt nguồn boundary/buildings; kiểm tra license và attribution.
- [ ] Tải source snapshot, lưu checksum, timestamp, version và URL.
- [ ] Chuẩn hóa geometry, CRS, external IDs và manifest.
- [ ] Preflight offline: geometry validity, duplicate IDs, bounds, counts, null/empty geometry.
- [ ] Sinh outputs mới, không ghi đè source/backup cũ.
- [ ] Chốt expected counts/extent từ manifest.
**Deliverable:** reproducible Ingolstadt base GIS snapshot và manifest.

### P3-00C — Backup và bảo toàn Bến Thành
- [ ] Xác định chính xác Compose project, PostgreSQL container, volume name, image/version, DB name/user.
- [ ] Ghi migration history, row counts và region code.
- [ ] Tạo logical backup pg_dump -Fc; globals dump pg_dumpall --globals-only nếu cần roles/grants.
- [ ] Dừng PostgreSQL sạch; tạo cold archive volume.
- [ ] SHA-256 dump/archive; ghi timestamp, image/version và sizes.
- [ ] Xác minh pg_restore --list và tar -tzf.
- [ ] Xác nhận volume cũ còn nguyên; không đổi tên/xóa/prune.
- [ ] Nếu backup chưa xác minh, dừng cutover và khởi động lại stack cũ nếu cần.
**Gate:** người dùng xem và xác nhận báo cáo backup trước khi tạo volume mới.

### P3-00D — Tạo PostgreSQL volume Ingolstadt
- [ ] Chọn tên volume riêng sau khi xác nhận Compose project thật (ví dụ <compose-project>_postgres_data_ingolstadt).
- [ ] Cập nhật Compose mount volume mới; volume Bến Thành vẫn độc lập.
- [ ] Tuyệt đối không dùng docker compose down -v, docker volume prune hoặc docker volume rm.
- [ ] Start PostgreSQL mới, chờ healthcheck.
- [ ] Chạy SQLx migrations hiện hành trên database trống.
- [ ] Xác nhận PostGIS, schema, indexes và migration history.
- [ ] Xác nhận backend kết nối đúng database/volume mới.
**Deliverable:** PostgreSQL Ingolstadt độc lập, đã migrate.

### P3-00E — Import và nghiệm thu GIS
- [ ] Nạp boundary/buildings vào staging.
- [ ] Preflight theo manifest đã duyệt.
- [ ] Import vào database Ingolstadt trong transaction.
- [ ] Xác nhận không có region/building Bến Thành trong database mới.
- [ ] Kiểm tra counts, extent, CRS, geometry validity, duplicate IDs, FK và spatial indexes.
- [ ] Kiểm tra API region/buildings và Cesium camera/default extent.
- [ ] Cập nhật fixtures/tests/docs theo inventory P3-00A.
- [ ] Chạy các kiểm tra liên quan một lần sau thay đổi; lưu log/artifact.
**Deliverable:** base GIS Ingolstadt được import, API/map đọc đúng dữ liệu.

### P3-00F — Population, simulation và application cutover
- [ ] Xác định cohort building cần mô phỏng.
- [ ] Nhập population thủ công theo building ID mới và ghi chú nguồn nhập liệu.
- [ ] Tạo simulation run mới; không copy history Bến Thành.
- [ ] Kiểm tra SIR/risk/hotspot bằng công thức hiện tại.
- [ ] Chỉ đổi app default sang Ingolstadt sau khi các gate trước đạt.
- [ ] Cập nhật README và local setup/import guide.
**Deliverable:** Ingolstadt là study area mặc định.

### P3-00G — Rollback và đóng task
- [ ] Tài liệu hóa cách dừng stack Ingolstadt và chuyển config về volume Bến Thành.
- [ ] Kiểm tra rollback ở mức không phá hủy; không restore đè volume cũ còn nguyên.
- [ ] Nếu volume cũ hỏng, restore logical dump vào volume riêng rồi xác minh.
- [ ] Giữ dump và cold archive đến khi người dùng duyệt xóa bằng tác vụ riêng.
- [ ] Lưu volume/container names, checksum, manifest, import report và migration version.
- [ ] Chỉ tick checklist khi có log/artifact/bằng chứng.

## 6. Safety gates

1. Không cutover trước khi logical dump và cold archive đã xác minh.
2. Tên volume/container/project phải lấy từ Docker thực tế, không đoán.
3. Volume Ingolstadt độc lập; không mount chung volume cũ.
4. Importer chỉ được ghi vào fresh target DB sau khi xác thực target.
5. Rollback bằng chuyển config về volume cũ; không restore đè.
6. Không chạy docker compose down --volumes, docker volume prune hoặc docker volume rm.

## 7. Tiêu chí nghiệm thu

- [ ] AOI Ingolstadt có nguồn boundary/buildings, manifest, CRS, license, timestamp và checksum.
- [ ] Geometry hợp lệ, external IDs ổn định, counts/extent khớp manifest.
- [ ] Logical dump và cold archive Bến Thành đọc được; volume cũ vẫn tồn tại.
- [ ] Volume Ingolstadt có tên riêng; database chạy migrations và PostGIS.
- [ ] Database mới chỉ chứa Ingolstadt, không có records Bến Thành.
- [ ] Building IDs mới; population nhập thủ công; simulation run mới.
- [ ] API/backend/Cesium hiển thị Ingolstadt; SIR/risk/hotspot không đổi.
- [ ] Có rollback instructions; không xóa volume/backup cũ.

## 8. Rủi ro

| Rủi ro | Biện pháp |
| --- | --- |
| Backup không đọc được | Gate backup; xác minh trước cutover |
| Nhầm volume/container | Inventory read-only; dùng tên thực tế |
| Sai CRS/extent | Manifest, preflight, extent checks |
| OSM identity thay đổi | Lưu external identity và source snapshot |
| Import chồng DB cũ | Guard target; chỉ import fresh DB |
| Population thiếu căn cứ | Nhập thủ công, ghi provenance |
| Hỏng SIR logic | Giữ nguyên engine/formulas; chỉ thay spatial data/config |

## 9. Dependencies và nguyên tắc
- P3-00 là prerequisite cho P3-01 integration vào building IDs Ingolstadt.
- Có thể khảo sát TUM song song ở mức nghiên cứu, nhưng không gắn model vào DB trước khi base GIS/building identity được nghiệm thu.
- Không thay đổi SIR engine hoặc Phase 2 formulas.
- Inventory trước, sửa sau; backup trước cutover; không đoán Docker names; không suy population; không tick TODO nếu chưa có bằng chứng.
