# [P3-01] - Triển khai mô hình kiến trúc đô thị LOD 3 (Architectural Model)

## 1. Mục tiêu

Bổ sung khả năng hiển thị mô hình kiến trúc bên ngoài ở mức Level of Detail 3 (LOD 3) cho project 3D GIS mô phỏng dịch tễ đô thị.

LOD 3 tập trung vào hình học và ngữ nghĩa của lớp vỏ công trình: mặt đứng, mái, cửa sổ, cửa ra vào và các chi tiết kiến trúc như ban công, mái hiên, ống khói hoặc phần nhô. Đây không phải mô hình nội thất.

**Định hướng triển khai:** Hybrid LOD3. Chỉ một tập hợp công trình đại diện có dữ liệu kiến trúc đủ tin cậy được cung cấp mô hình LOD 3; các công trình khác tiếp tục dùng hình học hiện tại/LOD thấp hơn. Không giả định toàn bộ footprint OSM có thể tự động chuyển thành LOD 3 chính xác.

## 2. Cơ sở và đánh giá khả thi

### 2.1. Nền tảng hiện có

- Frontend React + TypeScript + Vite đã tích hợp CesiumJS.
- Backend Rust + Axum có API công trình và khu vực.
- PostgreSQL + PostGIS đang quản lý footprint công trình (MultiPolygon, SRID 4326).
- Luồng mô phỏng SIR, kết quả theo công trình, phân loại rủi ro và hotspot đã có trong Phase 2.
- CI đã có kiểm tra Rust, frontend và tích hợp PostGIS.

### 2.2. Khoảng trống cần giải quyết

Footprint 2D và thuộc tính OSM thông thường không chứa đủ hình học mặt đứng, vị trí cửa, cửa sổ và chi tiết kiến trúc để tạo mô hình LOD 3 có căn cứ. Các tag như `height`, `building:levels`, `roof:shape`, `roof:height`, `building:part` có thể hỗ trợ dựng khối hoặc mái, nhưng không chứng minh được vị trí/kích thước cửa và cấu trúc façade.

Nguồn hình học LOD 3 cần đến từ một hoặc kết hợp các nguồn sau:

1. BIM/CAD do người dùng hoặc đơn vị quản lý cung cấp (ví dụ IFC, RVT/DWG sau khi chuyển đổi phù hợp).
2. CityGML hoặc mô hình 3D đô thị đã có semantic surfaces/openings.
3. Photogrammetry, terrestrial/mobile laser scanning hoặc point cloud có quy trình dựng mô hình và kiểm định.
4. Dựng thủ công bằng công cụ 3D cho số lượng nhỏ công trình demo, có ghi rõ là mô hình tái dựng/illustrative.

Không tự suy diễn cửa sổ, cửa ra vào hoặc chi tiết façade từ footprint. Nếu chỉ có footprint và height, kết quả phải được gắn nhãn LOD 1/LOD 2 hoặc conceptual model, không gọi là LOD 3.

## 3. Phạm vi

### In scope

- Chốt phiên bản định nghĩa LOD và mô hình dữ liệu trao đổi.
- Chọn một khu vực nhỏ và một số công trình đại diện làm pilot.
- Xây dựng quy trình tiếp nhận, kiểm tra, chuyển đổi và xuất bản asset 3D.
- Liên kết asset với `buildings.id` hiện có.
- Hiển thị LOD 3 trên CesiumJS, có fallback về hình học hiện tại.
- Lưu nguồn gốc, phiên bản, mức độ chi tiết và trạng thái kiểm định của từng asset.
- Giữ nguyên API và luồng mô phỏng dịch tễ hiện tại; mô hình 3D chỉ là lớp hiển thị được liên kết với building ID.
- Kiểm thử hình học, tọa độ, tải asset, hiệu năng và fallback.

### Out of scope

- Mô hình nội thất, phòng, cầu thang, đồ nội thất (không phải mục tiêu LOD 3 exterior).
- Dựng LOD 3 tự động cho toàn bộ thành phố.
- Khẳng định mô hình tái dựng từ ảnh/AI là as-built nếu chưa được kiểm chứng.
- Thay đổi công thức SIR, infection pressure, risk classification hoặc hotspot.
- Mô phỏng kết cấu, vật liệu, chiếu sáng vật lý hoặc BIM authoring đầy đủ.
- Bắt buộc triển khai Cesium ion hoặc dịch vụ thương mại.

## 4. Quyết định kỹ thuật đề xuất

### 4.1. Chuẩn mô hình và cách phân phối

- Dùng CityGML 3.0 làm tham chiếu ngữ nghĩa/LOD cho mô hình đô thị; nếu dữ liệu đầu vào là CityGML 2.0/IFC thì phải ghi nhận phiên bản nguồn và quy tắc chuyển đổi.
- Dùng glTF/GLB cho asset đơn lẻ ở pilot; đánh giá 3D Tiles 1.1 khi cần streaming, phân cấp tileset hoặc nhiều công trình.
- CesiumJS hiển thị asset qua `Model`/glTF hoặc `Cesium3DTileset` tương ứng với định dạng được chọn.
- Không nhúng mesh lớn trực tiếp vào JSON API. API chỉ trả metadata và URL asset; asset được phục vụ qua HTTP(S) static/object storage.
- Giữ asset có hệ tọa độ/định vị rõ ràng; ghi nhận CRS nguồn, transform sang WGS84/ECEF hoặc cơ chế định vị phù hợp với Cesium. Không giả định tọa độ model local đã là tọa độ địa lý.

### 4.2. Mức LOD và fallback

Mỗi công trình có thể có nhiều representation. Backend trả representation tốt nhất hiện có, kèm `lod_level`, `asset_format`, `source_type`, `validation_status` và metadata định vị.

Fallback đề xuất:

1. LOD 3 asset đã kiểm định.
2. LOD 2/LOD 1 asset đã kiểm định nếu có.
3. Hình học footprint/extrusion hiện tại.
4. Không có height hợp lệ thì hiển thị footprint, không tự bịa chiều cao.

Không gắn nhãn LOD 3 cho mô hình chỉ có khối hộp, mái đơn giản hoặc texture giả lập không có openings/architectural geometry tương ứng.

### 4.3. Liên kết với dữ liệu hiện tại

- Dùng `buildings.id` làm khóa liên kết; không thay thế footprint gốc.
- Metadata asset có thể lưu trong bảng riêng, ví dụ `building_model_assets`, gồm: `id`, `building_id`, `lod_level`, `format`, `asset_uri`, `source_type`, `source_reference`, `source_crs`, `model_transform`, `version`, `validation_status`, `created_at`.
- Không lưu binary GLB/3D Tiles trực tiếp trong PostgreSQL.
- Thiết kế storage adapter để có thể dùng local/static storage trong development và object storage trong deployment; chỉ chốt nhà cung cấp sau khi pilot chứng minh nhu cầu.

### 4.4. Nguồn dữ liệu và provenance

Mỗi asset phải có:
- Nguồn dữ liệu và quyền sử dụng/giấy phép.
- Ngày thu thập hoặc phiên bản nguồn.
- Phương pháp tạo: BIM conversion, CityGML import, photogrammetry/scan hoặc manual modeling.
- Độ chính xác/giới hạn đã biết.
- Người hoặc quy trình kiểm định.
- Hash hoặc version để phát hiện asset bị thay đổi.

Nếu thiếu provenance hoặc quyền sử dụng, asset không được đưa vào dataset công khai/production.

## 5. Kế hoạch triển khai

### P3-01A — Khảo sát dữ liệu và chọn pilot

- [ ] Kiểm kê schema `buildings`, footprint, height/levels/roof tags và dữ liệu mẫu hiện có.
- [ ] Chọn 3–10 công trình đại diện trong một khu vực nhỏ để pilot.
- [ ] Xác định nguồn mô hình thực tế cho từng công trình (IFC/CityGML/scan/manual).
- [ ] Xác nhận giấy phép và quyền sử dụng dữ liệu.
- [ ] Ghi rõ công trình nào có dữ liệu đủ để đạt LOD 3; công trình nào chỉ có thể đạt LOD thấp hơn.
- [ ] Chốt tiêu chí nghiệm thu hình học và tọa độ trước khi phát triển.

**Deliverable:** data inventory, danh sách pilot, nguồn dữ liệu và quyết định go/no-go.

### P3-01B — Chuẩn hóa mô hình và pipeline asset

- [ ] Chốt profile LOD 3 exterior dựa trên CityGML 3.0; xác định tối thiểu WallSurface, RoofSurface, GroundSurface và Openings (Door/Window) khi có trong nguồn.
- [ ] Chọn định dạng lưu trữ/trao đổi trung gian và định dạng phân phối cho pilot.
- [ ] Xây dựng quy trình import/convert/validate/export có thể lặp lại.
- [ ] Kiểm tra geometry validity, normals, units, scale, orientation, origin và coordinate transform.
- [ ] Kiểm tra model không bị lệch khỏi footprint/building tương ứng.
- [ ] Tạo báo cáo provenance và validation cho từng asset.

**Deliverable:** pipeline có thể tái chạy và bộ asset pilot đã kiểm định.

### P3-01C — Backend metadata và asset delivery

- [ ] Thiết kế migration bảng metadata asset, FK tới `buildings.id`, index và unique/version policy.
- [ ] Lưu metadata, không lưu binary model trong database.
- [ ] Xây dựng API truy vấn representation theo `building_id` và mức LOD.
- [ ] API trả asset URI, format, LOD, source/provenance, transform và validation status.
- [ ] Kiểm soát URI/path, không cho phép client truy cập file tùy ý.
- [ ] Có fallback rõ ràng khi không có LOD 3 asset hoặc asset không hợp lệ.
- [ ] Cập nhật OpenAPI và integration tests.

**API contract dự kiến (sẽ chốt sau P3-01A/B):**

```http
GET /api/v1/buildings/{building_id}/models
GET /api/v1/buildings/{building_id}/models?max_lod=3
```

Không cam kết URL hoặc schema cuối cùng trước khi hoàn tất khảo sát asset/storage.

### P3-01D — CesiumJS rendering

- [ ] Thêm model layer riêng, không làm hỏng building footprint/extrusion hiện tại.
- [ ] Tải GLB hoặc 3D Tiles theo metadata backend trả về.
- [ ] Áp dụng model transform/anchor đã kiểm định.
- [ ] Chọn representation theo camera distance/availability nếu có nhiều LOD.
- [ ] Fallback sang mô hình hiện tại khi asset lỗi, tải chậm hoặc không tồn tại.
- [ ] Giữ khả năng pick/select building và ánh xạ về cùng `buildings.id`.
- [ ] Giữ nguyên màu/trạng thái SIR và risk overlay; không để model asset làm mất tương tác dịch tễ.
- [ ] Có loading/error state và cơ chế giải phóng tài nguyên khi đổi khu vực.

### P3-01E — Tích hợp, hiệu năng và nghiệm thu

- [ ] Kiểm thử tọa độ và alignment giữa model, footprint, terrain và building ID.
- [ ] Kiểm thử các trường hợp thiếu asset, asset hỏng, URI lỗi và CRS không hỗ trợ.
- [ ] Đo thời gian tải, kích thước asset, bộ nhớ GPU và FPS với pilot dataset.
- [ ] Kiểm tra nhiều model đồng thời và chuyển đổi giữa khu vực.
- [ ] Kiểm tra tương thích với SIR/risk/hotspot overlays.
- [ ] Tài liệu hóa pipeline cập nhật asset và rollback phiên bản.
- [ ] Chạy CI liên quan và cập nhật TODO theo bằng chứng thực tế.

## 6. Tiêu chí nghiệm thu

### Dữ liệu và hình học

- [ ] Mỗi công trình pilot có asset và provenance truy ngược được.
- [ ] Asset được gắn đúng `buildings.id`, không trùng hoặc liên kết nhầm.
- [ ] Mô hình được gọi là LOD 3 chỉ khi có hình học kiến trúc exterior đủ chi tiết, bao gồm façade/roof và openings hoặc architectural features tương ứng với profile đã chốt.
- [ ] CRS, đơn vị, scale, rotation và transform được xác định; model khớp footprint trong tolerance đã thống nhất.
- [ ] Asset invalid hoặc thiếu provenance không được đánh dấu validated.

### Backend và frontend

- [ ] API trả metadata representation ổn định và không trả binary model trong JSON.
- [ ] CesiumJS hiển thị đúng asset, vị trí và tỷ lệ.
- [ ] Fallback hoạt động khi thiếu/hỏng LOD 3 asset.
- [ ] Chọn công trình trên map vẫn trả đúng building ID.
- [ ] SIR, risk và hotspot visualization vẫn hoạt động trên cùng công trình.

### Hiệu năng

- [ ] Có benchmark trên pilot dataset, ghi rõ thiết bị/trình duyệt, số model, tổng dung lượng, thời gian tải và FPS.
- [ ] Chỉ bật 3D Tiles/streaming nếu benchmark cho thấy GLB đơn lẻ không đáp ứng yêu cầu.
- [ ] Không đặt ngưỡng hiệu năng tùy ý trước khi đo baseline; ngưỡng nghiệm thu phải được chốt từ kết quả pilot.

## 7. Rủi ro và biện pháp

| Rủi ro | Tác động | Biện pháp |
| --- | --- | --- |
| Không có dữ liệu façade/openings | Không thể tạo LOD 3 có căn cứ | Pilot nhỏ; dùng BIM/CityGML/scan hoặc manual model có provenance |
| Sai CRS/origin/scale | Model lệch vị trí hoặc kích thước | Bắt buộc lưu transform và kiểm tra alignment |
| Asset quá nặng | Tải chậm, giảm FPS/GPU memory | Tối ưu mesh/texture; dùng 3D Tiles khi cần |
| Nhầm LOD 2 với LOD 3 | Sai mô tả học thuật | Định nghĩa profile và validation checklist |
| Nguồn dữ liệu không rõ license | Không thể phát hành hợp lệ | Kiểm tra quyền sử dụng trước khi import |
| Tác động luồng SIR hiện tại | Mất tương tác hoặc sai liên kết công trình | Giữ `buildings.id` làm identity; model layer độc lập |
| Chi phí dựng thủ công tăng | Không mở rộng toàn đô thị | Hybrid LOD3, ưu tiên công trình đại diện |

## 8. Công nghệ tham khảo

- **OGC CityGML 3.0:** semantic city model và khái niệm LOD.
- **OGC 3D Tiles 1.1:** streaming và phân phối nội dung 3D quy mô lớn.
- **glTF/GLB:** định dạng asset 3D runtime.
- **IFC:** nguồn dữ liệu BIM khi được cung cấp.
- **CesiumJS:** rendering trên frontend hiện có.
- **PostGIS:** quản lý footprint, vị trí và liên kết công trình.
- **Blender / công cụ chuyển đổi phù hợp:** xử lý hoặc dựng asset pilot; công cụ cuối cùng sẽ chọn theo định dạng nguồn thực tế.

## 9. Dependencies

- Frontend CesiumJS và building identity hiện có.
- Backend building APIs và PostGIS schema hiện có.
- P2-08 3D visualization: có thể tích hợp vào layer visualization hiện hữu; không bắt buộc chặn khảo sát dữ liệu P3-01A.
- Một nguồn dữ liệu kiến trúc hợp lệ cho tối thiểu một số công trình pilot.

## 10. Nguyên tắc thực hiện

1. Bắt đầu bằng khảo sát dữ liệu và pilot, không bắt đầu bằng migration hoặc code rendering.
2. Không tự động đánh dấu LOD 3 nếu chỉ có footprint/height/roof tags.
3. Không suy đoán dân số, số tầng, vị trí cửa hoặc kiến trúc từ geometry thiếu dữ liệu.
4. Không thay đổi SIR domain logic trong task này.
5. Không triển khai toàn thành phố trước khi pilot chứng minh được chất lượng dữ liệu và hiệu năng.
6. Không tick TODO khi chưa có kết quả kiểm tra hoặc artifact chứng minh.


## 11. Quyết định phạm vi địa lý: thay hoàn toàn Bến Thành bằng Ingolstadt

**Quyết định đã được người dùng chốt:** chuyển study area chính của project từ Bến Thành (TP.HCM) sang Ingolstadt (Đức). Không duy trì hai region song song trong database vận hành mới. Database/volume Bến Thành phải được backup và giữ nguyên để rollback/đối chiếu; không xóa volume cũ trong phạm vi P3-01.

### 11.1. Nguyên tắc chuyển đổi

- Chuyển đổi là một lần cutover có backup, không phải import chồng dữ liệu Bến Thành vào database cũ.
- Tạo PostgreSQL Docker volume mới dành riêng cho Ingolstadt; giữ nguyên volume PostgreSQL cũ, không mount volume cũ vào service mới và không chạy `docker compose down --volumes` trong quá trình cutover.
- Database mới được khởi tạo từ migration hiện hành; sau đó mới nạp dataset Ingolstadt. Không copy trực tiếp data directory PostgreSQL cũ sang volume mới.
- Backup phải có cả logical dump (`pg_dump`) và cold volume archive sau khi PostgreSQL đã dừng sạch. Ghi SHA-256, thời điểm, image/version và kích thước; kiểm tra archive/dump có thể đọc trước khi cutover.
- Giữ source snapshot, provenance, license và checksum bên ngoài database. Không đưa file PBF/CityGML/GLB lớn vào Git nếu vượt chính sách repository.
- Không tái sử dụng UUID building của Bến Thành cho công trình Ingolstadt. Tạo building records mới từ external source identity; population và simulation phải được nhập/khởi tạo lại, không sao chép giá trị của Bến Thành.
- SIR engine, công thức infection pressure, risk và hotspot không đổi. Chỉ dữ liệu không gian, building identity, population input và simulation run mới thay đổi.

### 11.2. File và thành phần dự kiến phải thay/cập nhật

Các đường dẫn dưới đây là phạm vi cần rà soát và cập nhật; tên file nguồn/output cuối cùng được chốt sau khi inventory file local và nguồn Ingolstadt được xác minh.

| File/thành phần hiện tại | Hành động dự kiến |
| --- | --- |
| `data/sample/README.md` | Viết lại mô tả study area, nguồn, license, CRS, snapshot và quy trình tái tạo cho Ingolstadt |
| `data/sample/source/README.md` | Thay hướng dẫn nguồn Bến Thành bằng nguồn boundary/OSM/CityGML Ingolstadt và provenance |
| `data/sample/source/hcm_boundary.geojson` | Thay bằng boundary Ingolstadt đã kiểm tra, đặt tên trung tính hoặc theo khu vực mới |
| `data/sample/source/vietnam-latest.osm.pbf` | Không dùng nữa; thay bằng Germany PBF hoặc regional extract phù hợp, ưu tiên extract nhỏ |
| `data/sample/processed/hcm_boundary.geojson` | Thay bằng boundary đã chuẩn hóa EPSG:4326 |
| `data/sample/processed/hcm_buildings.geojson` | Thay bằng footprint Ingolstadt có external IDs ổn định |
| `scripts/gis/prepare_osm_data.sh` | Bỏ URL/biến/tên HCMC hardcode; nhận dataset/AOI config rõ ràng và sinh outputs Ingolstadt |
| `scripts/gis/import_sample_to_postgis.sh` | Bỏ tên file, count và region code hardcode; nhận manifest/config đã duyệt; thêm chế độ fresh-database import và kiểm tra target DB |
| `scripts/gis/sql/kan14_preflight.sql` | Kiểm tra schema, CRS, geometry, identity, AOI và count theo manifest mới |
| `scripts/gis/sql/kan14_import.sql` | Thay region code/name/source metadata; upsert chỉ trên database mới; không dùng import chồng lên volume Bến Thành |
| `scripts/gis/sql/kan14_verify.sql` | Kiểm tra đúng region code Ingolstadt, footprint và số lượng theo manifest |
| `.github/workflows/kan-14-postgis-import.yml` | Đổi workflow labels/inputs/count; không cho CI phá hủy volume production/local; dùng database test ephemeral |
| `docker-compose.yml` | Định nghĩa volume mới có tên rõ ràng cho Ingolstadt, giữ volume Bến Thành độc lập; cấu hình qua biến hoặc profile để tránh vô tình mount nhầm |
| `README.md` và tài liệu GIS | Đổi địa điểm, nguồn dữ liệu, hướng dẫn setup/import và attribution |
| Frontend map defaults / fixtures / seed data | Rà soát tọa độ mặc định, camera, region selector, sample fixtures và test assertions đang gắn Bến Thành |
| Backend config/tests | Rà soát region code, count, bounding box và dữ liệu test hardcode; không sửa SIR domain logic |

Không thay các migration đã chạy trên volume cũ chỉ để đổi tên region hoặc đổi seed data. Migration là lịch sử schema. Database mới sẽ chạy migration hiện có; chỉ thêm migration mới nếu cần schema metadata asset 3D hoặc điều chỉnh contract thực sự cần thiết.

### 11.3. Dataset Ingolstadt và liên kết LOD 3

Tách rõ hai lớp dữ liệu:

1. **Base GIS dataset:** boundary, footprint, external identity, building type và height/roof attributes khi nguồn cung cấp; geometry phải được chuẩn hóa về EPSG:4326 và giữ provenance.
2. **LOD 3 asset dataset:** CityGML/IFC/scan-derived source và asset phân phối GLB/3D Tiles. Asset phải có mapping xác định tới đúng building record trong base GIS dataset.

Không giả định các model LOD 3 mẫu ở Ingolstadt tự động có cùng ID với OSM. P3-01A phải lập mapping audit theo vị trí/footprint/nguồn tham chiếu; mapping không chắc chắn phải để unresolved, không tự gắn nhầm. Chỉ công trình có mapping đã kiểm định mới được hiển thị LOD 3 gắn với SIR building. Các footprint còn lại dùng LOD thấp hơn/fallback.

Population vẫn là input thủ công theo building ID mới. Cần xác định lại population cohort cho Ingolstadt; không suy population từ diện tích footprint, số tầng, OSM tags hoặc dữ liệu mô hình kiến trúc.

### 11.4. Database cutover và Docker volume

Thực hiện theo thứ tự, có checkpoint/approval giữa backup và cutover:

**Gate A — Inventory và backup volume Bến Thành**
- [ ] Xác định chính xác Compose project name, container PostgreSQL, volume name thực tế, PostgreSQL image/version, DB name/user và trạng thái hiện tại.
- [ ] Ghi nhận row counts và danh sách migrations đã áp dụng; ghi lại dataset/region code hiện tại.
- [ ] Tạo logical backup bằng `pg_dump -Fc` và metadata bằng `pg_dumpall --globals-only` nếu cần giữ role/grants.
- [ ] Dừng PostgreSQL sạch; tạo cold archive của volume cũ bằng helper container chỉ đọc volume.
- [ ] Tạo SHA-256 cho dump và archive; kiểm tra `pg_restore --list` và `tar -tzf` thành công.
- [ ] Không xóa, prune hoặc đổi tên volume cũ. Khởi động lại stack cũ nếu cutover chưa được phê duyệt.

**Gate B — Tạo volume Ingolstadt độc lập**
- [ ] Chọn tên volume tường minh, ví dụ `<compose-project>_postgres_data_ingolstadt`; tên thực tế phải được xác nhận từ Docker trước khi dùng.
- [ ] Cập nhật Compose để service PostgreSQL mới mount volume Ingolstadt, trong khi volume Bến Thành vẫn tồn tại độc lập.
- [ ] Không dùng `docker compose down -v`, `docker volume prune` hoặc lệnh xóa volume.
- [ ] Start PostgreSQL mới và backend; chờ healthcheck.
- [ ] Chạy SQLx migrations trên database trống; xác nhận PostGIS và schema/index cần thiết.

**Gate C — Nạp dataset mới**
- [ ] Nạp staging boundary/footprints.
- [ ] Chạy preflight và kiểm tra manifest/count/CRS/geometry/duplicate IDs/AOI.
- [ ] Import region Ingolstadt và buildings vào database mới trong transaction.
- [ ] Kiểm tra không còn region/building Bến Thành trong database mới.
- [ ] Kiểm tra count, extent, geometry validity, FK và truy vấn spatial index.
- [ ] Nạp metadata LOD 3 sau khi mapping building ID đã được duyệt; không để asset mapping chưa xác thực ảnh hưởng base import.

**Gate D — Dữ liệu mô phỏng và cutover ứng dụng**
- [ ] Nhập population thủ công cho cohort Ingolstadt.
- [ ] Tạo simulation run mới; không migrate simulation history Bến Thành sang building IDs mới.
- [ ] Kiểm tra API region/buildings, map camera/default extent, pick building và spatial query.
- [ ] Kiểm tra SIR/risk/hotspot trên dataset mới mà không đổi thuật toán.
- [ ] Chỉ sau khi nghiệm thu mới chuyển cấu hình mặc định của app sang volume/dataset Ingolstadt.

**Gate E — Rollback**
- [ ] Rollback bằng cách dừng stack Ingolstadt và chuyển Compose/config về volume Bến Thành đã giữ nguyên.
- [ ] Không restore dump lên volume cũ nếu volume cũ vẫn nguyên vẹn; ưu tiên giữ volume cũ bất biến.
- [ ] Nếu volume cũ bị hỏng, restore logical dump vào volume mới riêng và xác minh trước khi thay thế.
- [ ] Giữ cả backup dump và cold archive đến khi người dùng xác nhận có thể xóa; việc xóa backup là tác vụ riêng cần phê duyệt.

### 11.5. Điều kiện nghiệm thu cutover

- [ ] Backup logical và cold volume của Bến Thành tồn tại, checksum hợp lệ, có thể đọc; volume cũ vẫn còn trong Docker.
- [ ] Volume PostgreSQL mới có tên riêng, không trùng volume cũ.
- [ ] Database mới chạy đầy đủ migrations và PostGIS.
- [ ] Database mới chỉ chứa study area Ingolstadt và dataset snapshot đã duyệt.
- [ ] Không có building record nào được gắn LOD 3 asset bằng mapping không chắc chắn.
- [ ] Population được nhập thủ công và simulation run mới được tạo.
- [ ] API, Cesium map, SIR/risk/hotspot hoạt động trên dataset mới.
- [ ] Có hướng dẫn rollback đã được kiểm tra ở mức an toàn; không xóa volume/backup cũ trong task này.

### 11.6. Lưu ý vận hành an toàn

- Không chạy các lệnh destructive như `docker compose down --volumes`, `docker volume rm`, `docker volume prune` trong task cutover.
- Không chạy importer mới trên database Bến Thành đang vận hành.
- Không thay password/credential bằng giá trị mẫu trong Compose; tiếp tục dùng biến môi trường/secrets hiện có.
- Các lệnh PowerShell cụ thể chỉ được chốt sau Gate A khi đã xác định volume/container/project names thật trong môi trường người dùng.
- Chưa tick bất kỳ checklist nào trong phần này cho đến khi có artifact/log hoặc kết quả xác minh tương ứng.
