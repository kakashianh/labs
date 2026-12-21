# [P3-02] - Floor-level Population and Epidemic Modeling

## 1. Mục tiêu

Mở rộng mô hình dân số và dịch tễ từ cấp building sang cấp floor để có thể nhập dân số, theo dõi trạng thái SIR và trực quan hóa rủi ro theo từng tầng.

P3-02 là domain capability độc lập với LOD3. Một building có thể chạy mô phỏng theo tầng dù chưa có mô hình LOD3; ngược lại, có LOD3 không đồng nghĩa đã có dữ liệu dân số theo tầng.

## 2. Quyết định và nguyên tắc

- Dữ liệu population theo tầng phải là dữ liệu được nhập/cung cấp có provenance; không suy ra từ diện tích sàn, số tầng, footprint, OSM, CityGML/LOD3 hoặc hình học 3D.
- Floor là đơn vị dữ liệu domain gắn với `buildings.id`, không phải mesh/feature trong asset LOD3.
- Một building có thể chưa có dữ liệu floor. Hệ thống phải tiếp tục hỗ trợ mô phỏng building-level hiện tại.
- Khi một building được mô phỏng floor-level, tổng population các floor phải khớp population cấp building theo quy tắc được xác định; không tự phân bổ phần chênh lệch.
- Không thay đổi hoặc làm sai lệch kết quả của luồng SIR building-level hiện tại. Cần backward compatibility và migration rõ ràng.
- Không tự giả định lây nhiễm giữa các tầng. Cơ chế intra-floor và inter-floor phải được mô tả, cấu hình và kiểm định riêng.
- Không coi floor area, building height hay số tầng là đại diện cho population.
- Giữ nguyên nguyên tắc population là input thủ công đã thống nhất trong P3-00.

## 3. Phạm vi

### In scope
- Thiết kế floor identity và floor metadata gắn với building.
- Nhập, cập nhật, kiểm tra và provenance population theo tầng.
- Xác định trạng thái SIR ở cấp floor và cách tổng hợp lên building.
- Đánh giá, thiết kế và triển khai cơ chế truyền nhiễm trong cùng tầng/giữa tầng nếu có dữ liệu hoặc giả định được phê duyệt.
- API, frontend và Cesium interactions để chọn tầng và xem population/SIR/risk.
- Kiểm tra tương thích với building-level simulation và dữ liệu thiếu.

### Out of scope
- Tự động suy dân số từ kiến trúc, diện tích hoặc dữ liệu bản đồ.
- Yêu cầu mọi building phải có floor data.
- Yêu cầu LOD3 để tạo floor records hoặc chạy mô phỏng.
- Thay đổi công thức SIR building-level hiện tại khi chưa có đánh giá và approval riêng.
- Khẳng định kết quả là mô phỏng tiếp xúc thực tế nếu không có dữ liệu hoạt động/di chuyển phù hợp.

## 4. Domain model dự kiến

Schema cụ thể phải dựa trên inventory và conventions hiện tại; không tạo migration trước khi xác nhận model/schema hiện có.

### Floor
Các thuộc tính ứng viên:
- `id`: floor UUID/primary key.
- `building_id`: FK tới `buildings.id`.
- `floor_number`: số tầng có dấu; cần quy ước rõ ground floor, basement và mezzanine.
- `label`: nhãn hiển thị, ví dụ Ground, 1, 2, B1.
- `elevation_m`: cao độ sàn theo vertical reference đã xác định; nullable nếu chưa có nguồn.
- `floor_area_m2`: diện tích sàn đã được cung cấp/đo; nullable, không dùng tự suy population.
- `source/provenance`: nguồn, thời điểm, phương pháp thu thập và người/đơn vị cung cấp khi phù hợp.
- `created_at/updated_at`.

### Floor population
Có thể đặt population trực tiếp trong floor hoặc bảng snapshot riêng tùy lịch sử thay đổi và simulation design:
- `floor_id`, `population`, `effective_at` hoặc `dataset_version`.
- `source_type`, `source_reference`, `notes`.
- Validation: population là số nguyên không âm; không cho phép duplicate snapshot hiệu lực ngoài quy tắc đã chọn.

### Floor epidemic state
State phải gắn với simulation/time step, không ghi đè population gốc:
- `simulation_id`, `floor_id`, `time_step`.
- `susceptible`, `infected`, `recovered`.
- Invariant: S, I, R không âm; S + I + R = population của floor tại snapshot tương ứng.
- Cần xác định xử lý population thay đổi giữa các time step; mặc định không thay đổi population trong một run.

Đây là domain proposal, không phải cam kết tên bảng/cột cuối cùng. P3-02A phải kiểm tra schema hiện hữu và đề xuất migration tương thích.

## 5. Mô hình dịch tễ và tính nhất quán

### Baseline
- Giữ nguyên building-level SIR làm baseline và fallback.
- Floor-level SIR chạy trên những building có floor population hợp lệ và được đánh dấu sử dụng floor mode.
- SIR ở cấp building được tổng hợp từ floor states:
  - (S_b = sum_f S_f)
  - (I_b = sum_f I_f)
  - (R_b = sum_f R_f)
  - (N_b = sum_f N_f)
- Kiểm tra tổng population floor bằng population building trước khi start floor-mode simulation; không tự cân bằng hoặc phân bổ chênh lệch.
- Một simulation run phải có mode rõ ràng (building-level hoặc floor-level/mixed nếu sau này được duyệt); không trộn state không có quy tắc tổng hợp.

### Transmission
- P3-02C trước tiên phải mô tả mô hình intra-floor và inter-floor, tham số, đơn vị, assumptions và dữ liệu cần thiết.
- Không mặc định lây nhiễm giữa hai tầng chỉ vì chúng cùng building; cũng không mặc định không có lây nhiễm.
- Nếu chưa có dữ liệu để hiệu chỉnh inter-floor transmission, có thể đề xuất baseline chỉ mô phỏng trong từng floor và ghi rõ giới hạn; mọi cross-floor coupling cần approval trước khi triển khai.
- Không tự động áp dụng công thức neighbor pressure building-level cho floors nếu chưa xác định lại distance/adjacency semantics.
- Nếu mở rộng lây nhiễm giữa building và floor, phải định nghĩa rõ mapping giữa floor nodes, building nodes, khoảng cách, trọng số và tránh double-counting.

### Risk
- Risk ratio ở floor: (I_f/N_f) khi (N_f > 0).
- Building risk từ floor mode phải được tính từ aggregate (I_b/N_b), không lấy trung bình không trọng số các tỷ lệ floor.
- Ngưỡng risk hiện tại của project chỉ được tái sử dụng nếu chủ động xác nhận phù hợp; không diễn giải là ngưỡng y tế.

## 6. Kế hoạch triển khai

### P3-02A — Domain and data inventory
- [ ] Inventory schema hiện tại của buildings, population, simulations, time steps và SIR state.
- [ ] Xác định population building hiện được lưu ở đâu, đơn vị, validation và lifecycle.
- [ ] Xác định floor numbering convention (basement, ground, mezzanine, upper floors).
- [ ] Chốt domain identity và quan hệ floor-building.
- [ ] Chọn cách lưu population snapshot và provenance.
- [ ] Đề xuất migration/API compatibility; chưa sửa schema trước khi review.
**Deliverable:** domain model proposal, data dictionary và migration design.

### P3-02B — Floor data and population ingestion
- [ ] Implement floor records và migration đã được review.
- [ ] Implement ingestion/manual entry API hoặc workflow.
- [ ] Validate floor belongs to building; floor number/label theo convention.
- [ ] Validate population integer, non-negative và source/provenance.
- [ ] Validate tổng floor population khớp building population trước khi bật floor mode.
- [ ] Có trạng thái rõ ràng cho missing/partial/unverified floor data; không tự điền giá trị.
- [ ] Cung cấp import template và ví dụ dữ liệu nhỏ phục vụ demo.
**Deliverable:** floor inventory và population dataset có thể audit.

### P3-02C — Floor-level SIR engine
- [ ] Viết specification cho floor-level SIR và mode selection.
- [ ] Chốt cách khởi tạo S/I/R theo floor; không tự chia infected/recovered nếu input không được cung cấp hoặc rule chưa được duyệt.
- [ ] Implement synchronous time-step update nhất quán với nguyên tắc snapshot đầu bước của engine hiện tại.
- [ ] Implement aggregate floor states lên building.
- [ ] Kiểm tra conservation: S + I + R = N cho từng floor và building.
- [ ] Giữ building-level path hiện tại chạy được với building không có floor data.
- [ ] Xác định và ghi rõ transmission assumptions, đặc biệt inter-floor; không triển khai coupling chưa được duyệt.
**Deliverable:** floor SIR engine có invariants, test cases và tài liệu assumptions.

### P3-02D — Inter-floor / inter-building transmission
- [ ] Đánh giá dữ liệu cần thiết để mô hình hóa di chuyển/tiếp xúc giữa tầng.
- [ ] Định nghĩa node, edge, adjacency, distance/weight semantics và tránh double-counting.
- [ ] So sánh baseline không coupling với phương án inter-floor coupling.
- [ ] Chỉ triển khai coupling sau khi assumptions, parameters và validation strategy được review/approval.
- [ ] Nếu thiếu dữ liệu, giữ baseline đơn giản và ghi rõ giới hạn.
**Deliverable:** transmission model decision record và implementation nếu được duyệt.

### P3-02E — API and Cesium floor visualization
- [ ] Thiết kế API lấy floor list và floor-level population/SIR/risk theo simulation/time step.
- [ ] UI cho phép chọn building và floor, xem population/S/I/R/risk.
- [ ] Hiển thị floor state trong Cesium bằng floor-aware selection/overlay phù hợp với dữ liệu có thật.
- [ ] Không yêu cầu LOD3: fallback hiển thị bằng floor panel/stacked levels hoặc 2D list khi building chỉ có footprint/extrusion.
- [ ] Nếu có LOD3, mapping floor UI với model metadata chỉ là enhancement; không coi mesh là nguồn population.
- [ ] Đảm bảo picking trả đúng `building_id` và `floor_id`.
**Deliverable:** API và UI floor-level có fallback.

### P3-02F — Validation and acceptance
- [ ] Test building không có floor data vẫn chạy building-level simulation.
- [ ] Test floor population tổng khớp building population.
- [ ] Test từ chối floor-mode khi floor data thiếu/không nhất quán.
- [ ] Test SIR invariants cho mỗi floor và aggregate building.
- [ ] Test deterministic time-step behavior với cùng input/config.
- [ ] Test risk aggregation dùng tổng infected / tổng population.
- [ ] Test API/UI selection và fallback khi không có LOD3.
- [ ] Ghi rõ limitations; không tuyên bố mô phỏng chính xác tiếp xúc thực tế nếu thiếu dữ liệu.
**Deliverable:** acceptance report và tài liệu sử dụng.

## 7. API dự kiến

Tên endpoint chỉ là đề xuất, cần khớp conventions hiện tại sau inventory:
- `GET /api/v1/buildings/{building_id}/floors`
- `POST /api/v1/buildings/{building_id}/floors` hoặc bulk import endpoint.
- `PUT /api/v1/floors/{floor_id}/population`
- `GET /api/v1/simulations/{simulation_id}/floors?time_step=...`
- `GET /api/v1/simulations/{simulation_id}/buildings/{building_id}/floor-states?time_step=...`

Không tạo endpoint cho đến khi API patterns và authorization hiện tại được kiểm tra.

## 8. Dependencies

- P3-00: prerequisite cho study area Ingolstadt và building identities mới. P3-02 domain design có thể khảo sát song song, nhưng dữ liệu floor gắn với building IDs chỉ import sau P3-00 base GIS acceptance.
- P3-01: không phải dependency bắt buộc. P3-02 phải hoạt động với building footprints/extrusions khi chưa có LOD3.
- Existing building-level SIR: baseline/fallback phải được bảo toàn.
- Floor population source: cần dữ liệu hoặc nhập liệu có kiểm chứng; không tự tạo population values cho production.

## 9. Risks and mitigations

| Rủi ro | Tác động | Biện pháp |
| --- | --- | --- |
| Không có floor population thực tế | Không thể mô phỏng floor-level có căn cứ | Manual input/import; đánh dấu missing, không suy diễn |
| Floor numbering không nhất quán | Nhầm tầng/hỏng mapping | Chốt convention và validation |
| Tổng floor population lệch building | Sai aggregate SIR | Hard validation; không auto-rebalance |
| Inter-floor transmission không có dữ liệu | Kết quả gây hiểu nhầm | Baseline đơn giản, ghi assumptions; approval trước coupling |
| Trộn building/floor modes | Double-counting hoặc sai state | Mode rõ ràng và aggregate rule |
| Phụ thuộc LOD3 | Chặn mô phỏng khi thiếu asset | Domain/API độc lập; visualization fallback |
| Population thay đổi giữa run | SIR conservation sai | Snapshot population theo run; quy định effective time |

## 10. Tiêu chí nghiệm thu

- [ ] Có domain model floor gắn với building ID, có convention và provenance.
- [ ] Population floor được nhập/cung cấp rõ nguồn; không suy từ geometry/LOD3.
- [ ] Tổng population floor được kiểm tra với building population; mismatch không được tự sửa.
- [ ] Floor SIR có state theo simulation/time step và invariants được kiểm thử.
- [ ] Building-level SIR hiện tại vẫn hoạt động với building không có floor data.
- [ ] Aggregate building state/risk từ floor states có công thức xác định.
- [ ] Transmission assumptions được tài liệu hóa; coupling liên tầng chỉ triển khai sau approval.
- [ ] API/UI cho phép xem floor-level data và fallback khi không có LOD3.
- [ ] Không thay đổi công thức SIR building-level hiện tại ngoài phạm vi đã review.
- [ ] Có acceptance report; checklist chỉ tick khi có bằng chứng.

## 11. Nguyên tắc thực hiện

1. Inventory schema và source data trước khi thiết kế migration.
2. Không suy population từ hình học, diện tích, số tầng hoặc LOD3.
3. Không tự phân bổ population hoặc initial infected/recovered.
4. Không thay đổi building-level SIR path ngoài quyết định đã review.
5. Không giả định inter-floor transmission; ghi assumptions và yêu cầu approval.
6. Không phụ thuộc P3-01/LOD3.
7. Không tick checklist khi chưa có bằng chứng.
