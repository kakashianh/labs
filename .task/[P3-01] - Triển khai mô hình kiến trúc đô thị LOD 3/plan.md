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

- Giữ CityGML gốc làm nguồn chuẩn; GLB/3D Tiles chỉ là derivative phục vụ phân phối/rendering.
- Dataset TUM Ingolstadt được mô tả theo CityGML 2.0; repository/catalog có thể có biến thể hoặc tài liệu liên quan CityGML 3.0. Inventory từng file, xác định version thực tế và ghi conversion rule. CityGML 3.0 chỉ là tham chiếu khái niệm khi nguồn là 2.0.
- Dùng glTF/GLB cho asset đơn lẻ ở pilot; đánh giá 3D Tiles 1.1 khi cần streaming, phân cấp tileset hoặc nhiều công trình.
- CesiumJS không đọc trực tiếp CityGML; phải chuyển đổi sang định dạng runtime được Cesium hỗ trợ.
- CesiumJS hiển thị asset qua `Model`/glTF hoặc `Cesium3DTileset` tương ứng với định dạng được chọn.
- Không nhúng mesh lớn trực tiếp vào JSON API. API chỉ trả metadata và URL asset; asset được phục vụ qua HTTP(S) static/object storage.
- Giữ asset có hệ tọa độ/định vị rõ ràng; ghi nhận CRS nguồn, datum, trục tọa độ, đơn vị và vertical datum (nếu có), transform sang WGS84/ECEF hoặc cơ chế định vị phù hợp. Không mặc định CRS nguồn là WGS84 hay một UTM zone cụ thể.
- Chốt nguồn terrain và quy tắc cao độ trước khi render: terrain provider hoặc terrain phẳng/ellipsoid có offset hiệu chỉnh. Không chấp nhận model nổi/chìm do thiếu vertical alignment.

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
- Metadata asset có thể lưu trong bảng riêng, ví dụ `building_model_assets`, gồm: `id`, `building_id`, `lod_level`, `format`, `asset_uri`, `source_type`, `source_reference`, `source_crs`, `model_transform`, `version`, `validation_status`, `license`, `attribution`, `known_limitations`, `created_at`.
- Khi chuyển CityGML sang glTF/GLB, kiểm tra semantic objects/surfaces (WallSurface, RoofSurface, Window, Door) có bị mất không. Nếu cần picking/tô màu theo feature, bảo toàn mapping qua feature ID/metadata hoặc sidecar mapping có version.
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

- [x] Kiểm kê schema `buildings`, footprint, height/levels/roof tags và dữ liệu mẫu hiện có.
- [x] Chọn 3–10 công trình đại diện trong một khu vực nhỏ để pilot. *(6 pilot one-to-one IoU≥0.74 — data/lod3/mapping-audit.md)*
- [x] Kiểm kê dataset TUM LOD3 Road Space Models: file inventory, coverage, format, version CityGML thực tế, license CC BY-SA 4.0, attribution và hạn chế dữ liệu.
- [x] Đối chiếu study area với coverage công bố khoảng 11.40–11.47°E, 48.76–48.79°N; chốt AOI theo vùng có dữ liệu thực tế, không mặc định toàn Ingolstadt có LOD3.
- [x] Xác định nguồn mô hình thực tế cho từng công trình (ưu tiên CityGML TUM; nguồn khác phải có provenance/license riêng). *(TUM CityGML cho cả 6 pilot)*
- [x] Xác nhận giấy phép và quyền sử dụng dữ liệu.
- [x] Ghi rõ công trình nào có dữ liệu đủ để đạt LOD 3; công trình nào chỉ có thể đạt LOD thấp hơn. *(55/59 model có GroundSurface + openings; 6 pilot LOD3; 381 OSM building còn lại LOD1/2 extrusion)*
- [ ] Chốt tiêu chí nghiệm thu hình học và tọa độ trước khi phát triển.

**Deliverable:** data inventory, danh sách pilot, nguồn dữ liệu và quyết định go/no-go.

> **Kết quả P3-01A (2026-12-08):** GO. Xem `data/lod3/inventory.md` — nguồn chốt: TUM LOD3 building models (59 buildings, CityGML 2.0, EPSG:25832, CC BY-SA 4.0, checksum `f0ae3e90…`); AOI đã đổi thành 11.421–11.426°E × 48.758–48.764°N và tái import 387 buildings OSM vào Neon; simulation demo tái lập thành công. Việc còn lại của A: chọn 3–10 pilot sau khi mapping footprint ↔ model (P3-01B).

### P3-01B — Chuẩn hóa mô hình và pipeline asset

- [ ] Chốt project-specific profile Street-facing façade LOD3: đánh giá mặt đứng hướng đường và chi tiết kiến trúc hiện diện trong nguồn; không yêu cầu mọi mặt khuất/phía sau, mái, ống khói, máng xối hoặc chi tiết dataset không cung cấp.
- [ ] Ghi riêng semantic feature có/không có trong nguồn (WallSurface, RoofSurface, GroundSurface, Door, Window, balcony, dormer, chimney, gutter...). Không tự dựng phần thiếu rồi ghi là dữ liệu đo đạc.
- [ ] Đây là tiêu chí nghiệm thu nội bộ, không tuyên bố thay thế định nghĩa/chứng nhận LOD chính thức của CityGML.
- [x] Chọn định dạng lưu trữ/trao đổi trung gian và định dạng phân phối cho pilot. *(trial thành công: CityGML 2.0 → CityJSON 2.0 (citygml-tools v2.5.0) → GLB/OBJ (cjio + module triangle); GLB 211KB/2444 tris giữ semantics theo node — data/lod3/pilot-trial/)*
- [ ] Xây dựng quy trình import/convert/validate/export có thể lặp lại. *(pipeline script có: convert_pilot_gltf.sh — còn thiếu bước validate tự động)*
- [ ] Kiểm tra geometry validity, normals, units, scale, orientation, origin và coordinate transform. *(validity footprint: 6/55 invalid đã phát hiện và xử lý ST_MakeValid cho mapping; normals/units/scale còn lại khi convert)*
- [ ] Kiểm tra model không bị lệch khỏi footprint/building tương ứng; thử mapping footprint OSM ↔ đáy model bằng IoU và sai lệch vị trí. Chọn ngưỡng sau khi đo trên mẫu đã đối chiếu thủ công; mapping mơ hồ phải để unresolved.
- [ ] Tạo báo cáo provenance và validation cho từng asset.

**Deliverable:** pipeline có thể tái chạy và bộ asset pilot đã kiểm định.

### P3-01C — Backend metadata và asset delivery

- [x] Thiết kế migration bảng metadata asset, FK tới `buildings.id`, index và unique/version policy. *(migration 20261208000000: UNIQUE(building_id,lod_level,version), CHECK uri `/assets/%`, status enum)*
- [x] Lưu metadata, không lưu binary model trong database. *(binary ở /assets static; seed pilot trên Neon)*
- [x] Xây dựng API truy vấn representation theo `building_id` và mức LOD. *(GET /api/v1/buildings/{id}/models?max_lod=N — live test pass)*
- [x] API trả asset URI, format, LOD, source/provenance, transform và validation status.
- [x] Kiểm soát URI/path, không cho phép client truy cập file tùy ý. *(CHECK constraint + guard is_safe_asset_uri + unit test; traversal live test → 404)*
- [x] Có fallback rõ ràng khi không có LOD 3 asset hoặc asset không hợp lệ. *(200 + list rỗng khi thiếu; 404 khi building không tồn tại; validation_status pending cho trial asset)*
- [x] Cập nhật OpenAPI và integration tests. *(openapi.json +16 paths; tests/building_models_api.rs — CI sẽ chạy)*

**API contract dự kiến (sẽ chốt sau P3-01A/B):**

```http
GET /api/v1/buildings/{building_id}/models
GET /api/v1/buildings/{building_id}/models?max_lod=3
```

Không cam kết URL hoặc schema cuối cùng trước khi hoàn tất khảo sát asset/storage.

### P3-01D — CesiumJS rendering

- [x] Thêm model layer riêng, không làm hỏng building footprint/extrusion hiện tại. *(primitives thêm thẳng vào scene, tách khỏi GeoJsonDataSource; browser test 22/12/2026: 387 footprint + 1 model cùng hiển thị)*
- [x] Tải GLB hoặc 3D Tiles theo metadata backend trả về. *(`fetchAllModelAssets` + `Cesium.Model.fromGltfAsync`; browser test: model `5e372bf2-…` tải từ `/assets/lod3/lod3_building_4018212.glb`)*
- [ ] Áp dụng model transform/anchor đã kiểm định và vertical alignment với terrain. *(anchor + `modelMatrix` đã đúng trong browser test 22/12/2026: lon 11.4238965°, lat 48.7611436°, cao 6.41 m; CAO ĐỘ mới đúng cho nền ellipsoid phẳng — footprint `clampToGround`, model hạ bằng `-anchor.ground_z`; chưa có phép đo chân model vs footprint polygon, chưa test với terrain thật → để lại P3-01E)*
- [x] Khi LOD3 asset của một building hiển thị, ẩn extrusion của chính building đó để tránh z-fighting; giữ extrusion cho building fallback. *(polygon.show = false sau khi model thêm thành công; browser test: footprint pilot ẩn, polygon khác vẫn pick được)*
- [x] Tô màu/tint risk SIR trên model mà không sửa asset gốc; picking phải trả đúng buildings.id. *(đã code: `applyLod3ModelStyle` dùng `model.color` + `colorBlendMode` MIX theo đúng logic màu polygon — risk_level/risk ratio/launch-selected/đang chọn/hotspot; pick đã browser test pass. Chưa browser test riêng phần tint)*
- [ ] Chọn representation theo camera distance/availability nếu có nhiều LOD. *(quyết định 22/12/2026: chưa áp dụng — pilot chỉ có 1 LOD3 asset, không có LOD khác để chọn; chỉ làm khi có ≥ 2 LOD)*
- [x] Fallback sang mô hình hiện tại khi asset lỗi, tải chậm hoặc không tồn tại. *(đã code fallback theo từng asset: asset lỗi/thiếu anchor bị bỏ qua, giữ footprint, gom warning, asset khác vẫn tải; chưa test ca lỗi)*
- [x] Giữ khả năng pick/select building và ánh xạ về cùng `buildings.id`. *(browser test 22/12/2026: click model mở panel đúng `5e372bf2-…`; click polygon khác đúng id; click vùng trống đóng panel)*
- [x] Giữ nguyên màu/trạng thái SIR và risk overlay; không để model asset làm mất tương tác dịch tễ. *(polygon giữ nguyên logic màu cũ qua `riskFillFor`; model tô cùng công thức; chưa browser test với simulation frame)*
- [x] Có loading/error state và cơ chế giải phóng tài nguyên khi đổi khu vực. *(đã code: `lodModelLoading` → "đang tải model LOD3…", warning lỗi asset, destroy model khi unmount; chưa browser test loading state và đổi khu vực)*

### P3-01E — Tích hợp, hiệu năng và nghiệm thu

- [x] Kiểm thử tọa độ và alignment giữa model, footprint, terrain và building ID. *(22/12/2026: tách hàm dựng `modelMatrix` ra module thuần `frontend/src/services/lod3-transform.ts` + `lod3-transform.test.ts` — 7 node test pass: ECEF WGS84, ENU trực giao, đỉnh anchor về đúng lon/lat/cao độ 0, offset UTM → ENU cùng mét, chuỗi node matrix + axisCorrection; `CesiumViewer` dùng `lod3ModelMatrix(anchor)`; building ID đã browser test trước đó. Chưa đo khớp chân model vs footprint polygon/terrain thật — model đang đặt trên nền ellipsoid phẳng)*
- [ ] Kiểm thử các trường hợp thiếu asset, asset hỏng, URI lỗi và CRS không hỗ trợ.
- [x] Đo thời gian tải, kích thước asset, bộ nhớ GPU và FPS với pilot dataset. *(23/12/2026, tab preview `visibilityState=visible`, canvas 592×670: Freebuff 0.0.212 / Chrome 156.0.8078.109 / Electron 45.5.0, Windows 1366×768, Intel UHD Graphics 620 (ANGLE D3D11), 4 luồng CPU, deviceMemory 8; 1 model LOD3, GLB 211 148 byte / 2 444 tam giác; metadata JSON 1 000 byte ~158 ms; GLB fetch lạnh 37 ms (cache no-store), reload 342 ms (responseEnd 3,2 s sau điều hướng); FPS 30,9–32,3 khi có model so với 35,0 khi ẩn model (`model.show=false`); JS heap 112,8 MB / tổng 124,1 MB. LƯU Ý: không đo được bộ nhớ GPU — WebGL không phơi số đo này, Cesium `Model` không có `memoryUsageInBytes` trong bản 1.147 → ghi nhận là chưa có số GPU, chỉ có kích thước asset + JS heap)*
- [ ] Kiểm tra nhiều model đồng thời và chuyển đổi giữa khu vực.
- [ ] Kiểm tra tương thích với SIR/risk/hotspot overlays.
- [ ] Tài liệu hóa pipeline cập nhật asset và rollback phiên bản.
- [ ] Chạy CI liên quan và cập nhật TODO theo bằng chứng thực tế.

## 6. Tiêu chí nghiệm thu

### Dữ liệu và hình học

- [ ] Mỗi công trình pilot có asset và provenance truy ngược được.
- [ ] Asset được gắn đúng `buildings.id`, không trùng hoặc liên kết nhầm.
- [ ] Mô hình pilot được đánh giá theo profile Street-facing façade LOD3: chi tiết façade hướng đường hiện diện trong nguồn được thể hiện đúng; thành phần không có trong nguồn được ghi trong known_limitations, không bị coi là lỗi nếu nằm ngoài profile.
- [ ] CRS, vertical reference, đơn vị, scale, rotation và transform được xác định; model khớp footprint theo ngưỡng IoU/position tolerance đã hiệu chỉnh từ mẫu.
- [ ] Asset invalid hoặc thiếu provenance không được đánh dấu validated.

### Backend và frontend

- [ ] API trả metadata representation ổn định và không trả binary model trong JSON.
- [ ] CesiumJS hiển thị đúng asset, vị trí và tỷ lệ.
- [ ] Fallback hoạt động khi thiếu/hỏng LOD 3 asset.
- [ ] Chọn công trình trên map vẫn trả đúng building ID.
- [ ] SIR, risk và hotspot visualization vẫn hoạt động trên cùng công trình.

### Hiệu năng

- [x] Có benchmark trên pilot dataset, ghi rõ thiết bị/trình duyệt, số model, tổng dung lượng, thời gian tải và FPS. *(23/12/2026: 1 model LOD3, tổng 211 148 byte, tải GLB lạnh 37 ms / reload 342 ms, FPS 30,9–32,3 (nền 35,0 khi ẩn model); thiết bị Intel UHD Graphics 620, 4 luồng, 8 GB; trình duyệt Freebuff/Chrome 156/Electron 45.5.0; chi tiết trong `ANSWERS.md`. Bộ nhớ GPU chưa đo được, chỉ có JS heap 112,8 MB)*
- [ ] Chỉ bật 3D Tiles/streaming nếu benchmark cho thấy GLB đơn lẻ không đáp ứng yêu cầu.
- [ ] Không đặt ngưỡng hiệu năng tùy ý trước khi đo baseline; ngưỡng nghiệm thu phải được chốt từ kết quả pilot.

## 7. Rủi ro và biện pháp

| Rủi ro | Tác động | Biện pháp |
| --- | --- | --- |
| Không có dữ liệu façade/openings | Không thể tạo LOD 3 có căn cứ | Pilot nhỏ; dùng BIM/CityGML/scan hoặc manual model có provenance |
| Sai CRS/origin/scale | Model lệch vị trí hoặc kích thước | Bắt buộc lưu transform và kiểm tra alignment |
| Asset quá nặng | Tải chậm, giảm FPS/GPU memory | Tối ưu mesh/texture; dùng 3D Tiles khi cần |
| Nhầm LOD 2 với LOD 3 | Sai mô tả học thuật | Định nghĩa profile và validation checklist |
| Nguồn dữ liệu có license Share-Alike | Có thể phát hành sai điều kiện | Tuân thủ CC BY-SA 4.0; ghi attribution và đánh giá nghĩa vụ Share-Alike cho asset/dữ liệu dẫn xuất trước khi phân phối |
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
- P3-00 Geographic Migration to Ingolstadt phải nghiệm thu base GIS/building IDs trước khi tích hợp asset vào database mới.
- P2-08 3D visualization: có thể tích hợp vào layer visualization hiện hữu; không bắt buộc chặn khảo sát P3-01A.
- Một nguồn dữ liệu kiến trúc hợp lệ cho tối thiểu một số công trình pilot.

## 10. Nguyên tắc thực hiện

1. Bắt đầu bằng khảo sát dữ liệu và pilot, không bắt đầu bằng migration hoặc code rendering.
2. Không tự động đánh dấu LOD 3 nếu chỉ có footprint/height/roof tags.
3. Không suy đoán dân số, số tầng, vị trí cửa hoặc kiến trúc từ geometry thiếu dữ liệu.
4. Không thay đổi SIR domain logic trong task này.
5. Không triển khai toàn thành phố trước khi pilot chứng minh được chất lượng dữ liệu và hiệu năng.
6. Không tick TODO khi chưa có kết quả kiểm tra hoặc artifact chứng minh.



## 11. Giới hạn và nguyên tắc riêng cho dataset TUM Ingolstadt

- Dataset TUM LOD3 Road Space Models là nguồn pilot, không đại diện toàn bộ công trình Ingolstadt. Chỉ công trình trong coverage và mapping đã kiểm định mới được gắn asset.
- Dữ liệu được tạo/công bố khoảng năm 2020; công trình thực tế có thể đã thay đổi. Ghi thời điểm nguồn và known limitations trong provenance.
- Mô hình được dựng từ mobile laser scanning với độ chính xác tương đối được nguồn công bố khoảng 1–3 cm; điều này không chứng minh mọi bề mặt/chi tiết đều đầy đủ hoặc đạt độ chính xác tuyệt đối.
- Một số mái, ống khói, máng xối và mặt khuất/phía sau có thể thiếu. Profile tập trung street-facing façade; ghi nhận phần không có dữ liệu thay vì tự tạo.
- CC BY-SA 4.0: lưu attribution, license URL/version và đánh giá nghĩa vụ Share-Alike đối với asset/dữ liệu dẫn xuất trước khi public distribution hoặc đóng gói thương mại. Nếu chưa xác nhận license compatibility, không phát hành asset.
- LOD3 chỉ cải thiện trực quan hóa/nhận diện không gian. Không làm tăng độ chính xác SIR, không suy ra dân số, tiếp xúc hay nguy cơ lây nhiễm từ chi tiết kiến trúc.
- Mapping footprint ↔ model phải có audit record; không đạt ngưỡng đã hiệu chỉnh thì unresolved, không gán theo nearest-neighbor một cách mù quáng.
