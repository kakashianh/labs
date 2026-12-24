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
- [x] Inventory schema hiện tại của buildings, population, simulations, time steps và SIR state. *(23/12/2026 — `P3-02A-domain-and-data-inventory.md` mục 1: 6 migration trong `backend/src/db/migrations`; `buildings` không có cột population/height/levels; population chỉ nằm trong `simulation_building_states` theo run + `simulation_runs.request_payload`; time step là cột trong `simulation_building_results` (step 0..steps, time=step×dt); SIR state building-level ở states/results; live API: 1 region, 387 buildings, run `5a637a2b-…` completed 30 building/41 step/1230 điểm. Không truy vấn trực tiếp PostgreSQL được (không có psql), số liệu runtime lấy qua API GET)*
- [x] Xác định population building hiện được lưu ở đâu, đơn vị, validation và lifecycle. *(23/12/2026 — mục 1.9: chỉ lưu theo run ở `simulation_building_states` (f64, cho phép số lẻ, > 0, conservation check), nhập tay qua `POST /api/v1/simulations/initialize`, `initial_s = N - I - R`, `population_source='manual'` CHECK cứng, không có bảng/API population building toàn cục; building thiếu population bị exclude `missing_population`; không sửa sau initialize. Ghi nhận README nói provenance trong manifest nhưng manifest không có trường population và P3-00F chưa tick)*
- [x] Xác định floor numbering convention (basement, ground, mezzanine, upper floors). *(chốt 23/12/2026 theo đề xuất P3-02A, mục 2.5 + `ANSWERS.md`: `floor_number NUMERIC(6,1)`: 0 = ground, +1.. = upper, -1.. = basement, `.5` chỉ cho mezzanine; `kind` ∈ basement/ground/upper/mezzanine + `label` hiển thị; unique `(building_id, floor_number)`, `(building_id, label)`; sort tăng dần; triển khai ở P3-02B)*
- [x] Chốt domain identity và quan hệ floor-building. *(chốt 23/12/2026 theo đề xuất P3-02A, mục 2.1/2.4: `floors.id` UUID PK, FK `building_id → buildings.id` ON DELETE RESTRICT, khóa nghiệp vụ `(building_id, floor_number)`, unique `(id, building_id)`; floor độc lập LOD3; triển khai ở P3-02B)*
- [x] Chọn cách lưu population snapshot và provenance. *(chốt 23/12/2026 theo đề xuất P3-02A, mục 2.2: bảng append-only `floor_population_snapshots` (`floor_id`, `version`, `population INTEGER >= 0`, `verification_status` unverified/verified/rejected, `source_type`, `source_reference`, `captured_at`, `notes`), unique `(floor_id, version)`; sửa = thêm version; snapshot mới luôn `unverified`; không tự điền)*
- [x] Đề xuất migration/API compatibility; chưa sửa schema trước khi review. *(23/12/2026 — mục 3/4: migration add-only `20261223000000_create_floor_domain.sql` (floors, floor_population_snapshots, simulation_floor_states, simulation_floor_results, `simulation_runs.simulation_mode` default `building`); giữ nguyên toàn bộ API building-level; API floor đề xuất + điểm cần review ở mục 5. Đã được chốt 7 quyết định theo đề xuất ngày 23/12/2026; migration/API/template được triển khai ở P3-02B)*
**Deliverable:** domain model proposal, data dictionary và migration design.

### P3-02B — Floor data and population ingestion
- [x] Implement floor records và migration đã được review. *(23/12/2026 — `backend/src/db/migrations/20261223000000_create_floor_domain.sql`: `floors`, `floor_population_snapshots`, `simulation_floor_states`, `simulation_floor_results`, `simulation_runs.simulation_mode` default `building`; review 23/12/2026 bổ sung migration `20261223000001_floor_state_snapshot_integrity.sql` (unique `(floor_id, id, population)` trên snapshots + composite FK từ `simulation_floor_states` để state chỉ trỏ snapshot cùng floor và đúng population); đã áp dụng trên Neon lúc 01:51 UTC và 02:07 UTC (`migrations applied successfully`) và test qua `db::run_migrations` trên PostGIS 17-3.5 container; `cargo check --all-targets` pass)*
- [x] Implement ingestion/manual entry API hoặc workflow. *(23/12/2026 — `backend/src/routes/floors.rs`: `GET/POST /api/v1/buildings/:building_id/floors`, `PUT /api/v1/floors/:floor_id/population`, `POST /api/v1/floors/:floor_id/population/:version/verify`, `POST /api/v1/buildings/:building_id/floors/validate-population`, `POST /api/v1/floors/import`; cập nhật `openapi.json` + test `routes/openapi.rs` (review 23/12/2026: thêm ErrorResponse refs cho mọi response lỗi floor, mô tả provenance fallback, 106 `$ref` đều resolve); `floor_api` integration test pass; thêm `simulation_mode` (additive) vào `GET /api/v1/simulations/{id}`)*
- [x] Validate floor belongs to building; floor number/label theo convention. *(23/12/2026 — `simulation/floor.rs::{validate_floor_convention, validate_floor_attributes}` + unit tests convention/attributes; API trả 404 building/floor không tồn tại, 400 sai `floor_number`/`kind`/`label`, 409 trùng `floor_number`/`label`; integration `floor_api` pass)*
- [x] Validate population integer, non-negative và source/provenance. *(23/12/2026 — `validate_floor_population`, `validate_floor_source_type`, `validate_snapshot_provenance`, `validate_floor_provenance`; DB CHECK `population >= 0`, snapshot `source_type`/`source_reference` không rỗng; snapshot mới append-only version + luôn `unverified`; `GET floors` trả provenance của snapshot mới nhất (`population_source_type`/`population_source_reference`/`population_captured_at`) để audit; integration test 400 cho -1, thiếu provenance, `source_type=bim` trên snapshot, envelope `bim` thiếu per-floor snapshot source, và override provenance từng floor)*
- [x] Validate tổng floor population khớp building population trước khi bật floor mode. *(23/12/2026 — `evaluate_floor_readiness`: exact sum (`i64`/integer) phải bằng building population, > 0; trả `population_matches=false` + `floor_population_mismatch` khi lệch (kể cả 20.5); import kiểm tra exact sum từng building, lệch → 400 + rollback toàn bộ; integration test với 21, 20.5, 20, import mismatch/unknown building)*
- [x] Có trạng thái rõ ràng cho missing/partial/unverified floor data; không tự điền giá trị. *(23/12/2026 — `CoverageStatus` missing/partial/rejected/unverified/complete + `missing_snapshot_floor_ids`/`unverified_floor_ids`/`rejected_floor_ids`; `GET floors` trả coverage; `validate-population` trả `floor_mode_eligible` + `reasons` (`missing_floor_data`, `incomplete_floor_data`, `rejected_floor_data`, `unverified_floor_data`, `floor_population_mismatch`); version mới `unverified` chặn lại; không suy diễn/không tự điền; unit + integration test pass)*
- [x] Cung cấp import template và ví dụ dữ liệu nhỏ phục vụ demo. *(23/12/2026 — `data/floors/floor-import.template.json`, `data/floors/floor-import.example.json`, `data/floors/README.md`; ví dụ dùng 2 building thật trong AOI (`5e372bf2-…` way/184065664, `00dc8ba2-…` way/188584199) với dân số minh họa ghi rõ không đo/không suy ra: 12+8=20, 9+5=14; chưa insert vào Neon, chỉ import qua test PostGIS container)*
**Deliverable:** floor inventory và population dataset có thể audit.

### P3-02C — Floor-level SIR engine
- [x] Viết specification cho floor-level SIR và mode selection. *(23/12/2026 — `P3-02C-floor-sir-spec.md`: mode chọn bằng `simulation_runs.simulation_mode`; `initialize` cũ giữ nguyên building, endpoint mới `POST /api/v1/simulations/initialize-floor` tạo run `floor`; `/run` rẽ nhánh theo mode, cùng request/response; floor mode local-only; giới hạn 500 building/1.000 floor/250.000 rows; error/strict validation; kế hoạch code mục 8 + test mục 9)*
- [x] Chốt cách khởi tạo S/I/R theo floor; không tự chia infected/recovered nếu input không được cung cấp hoặc rule chưa được duyệt. *(23/12/2026 — spec mục 3.2–3.4, D3–D5: mỗi floor bắt buộc `initial_infected` tường minh, `initial_recovered` mặc định 0, `initial_s = population_snapshot - initial_i - initial_r`; không có field seed cấp building/không auto-split; thiếu seed hoặc `I+R>N_f` → 400; population floor copy từ latest verified snapshot + `population_snapshot_id`; building population khớp tuyệt đối tổng floor)*
- [x] Implement synchronous time-step update nhất quán với nguyên tắc snapshot đầu bước của engine hiện tại. *(23/12/2026 — `backend/src/simulation/floor_sir.rs` (pure engine: state đầu bước, explicit Euler, clamp flow, tolerance `1e-9+1e-9*N`, floor `N=0` inert, sort deterministic, limits 500 building/1.000 floor/250.000 rows); `backend/src/simulation/mod.rs`; `backend/src/simulation/floor.rs` thêm `is_valid_building_population`; 8 unit test floor_sir (có test đối chiếu `sir::simulate`, bỏ helper chết sau review) + 3 unit test request/seed/field lạ trong `routes/floor_simulation_init.rs`; review: N=0 bắt buộc state 0 chính xác; `cargo test --lib` 103 passed, clippy/fmt pass)*
- [x] Implement aggregate floor states lên building. *(23/12/2026 — spec D9/mục 4.2: `S_b/I_b/R_b = Σ floor`, `N_b = Σ N_f`; `routes/floor_simulation_init.rs` ghi state floor + building aggregate strict trong một transaction; nhánh floor của `routes/spatial_simulation_run.rs` ghi `simulation_floor_results` + aggregate `simulation_building_results` + cập nhật run completed trong một transaction, consistency check 409; integration test `floor_simulation_api` xác nhận 18 floor rows + 12 building rows cho 3 floor/2 building/5 bước, aggregate khớp tổng floor từng bước; results/aggregate/risk-results/hotspots đọc được aggregate floor-mode (review 23/12/2026)*
- [x] Kiểm tra conservation: S + I + R = N cho từng floor và building. *(23/12/2026 — unit test `floor_sir.rs` kiểm tra conservation từng floor, aggregate, floor N=0, không seed, bounds; integration test `floor_simulation_api` kiểm tra DB mọi floor/building row thỏa `|S+I+R-N| <= 1e-9+1e-9*N`, mọi bước `|aggregate - Σ floor| <= 1e-9`, floor/building không seed đứng yên; review bổ sung 22 case reject strict (gồm missing_floor_data, initial_s, seed cấp building, >500 building, >1000 floor), consistency xóa floor của 1 building và radius 5000.1; tất cả pass)*
- [x] Giữ building-level path hiện tại chạy được với building không có floor data. *(23/12/2026 — `initialize` cũ giữ nguyên, nhánh building `/run` giữ nguyên adjacency/KAN-23 (chỉ thêm query mode trước khi rẽ nhánh); `floor_simulation_api` có regression building không floor: initialize/run building tạo 3 building rows, 0 floor rows, summary mode `building`; `floor_api` vẫn pass; `/run` building trên DB live vẫn chạy; lưu ý: `spatial_sir_initialization_api` không chạy được trong Docker-in-Docker local vì test cũ tự spawn Testcontainers, không phải do thay đổi P3-02C)*
- [x] Xác định và ghi rõ transmission assumptions, đặc biệt inter-floor; không triển khai coupling chưa được duyệt. *(23/12/2026 — spec mục 6, D6: baseline local-only, không lây giữa floor/building trong floor mode, không vertical adjacency/stairs/elevator/airflow/movement, cùng beta/gamma mọi floor, không điều chỉnh theo area/elevation/height/LOD3, `radius_m` không dùng; P3-02D mới bàn coupling sau approval; chưa triển khai coupling)*
**Deliverable:** floor SIR engine có invariants, test cases và tài liệu assumptions.

### P3-02D — Inter-floor / inter-building transmission
- [x] Đánh giá dữ liệu cần thiết để mô hình hóa di chuyển/tiếp xúc giữa tầng. *(23/12/2026 — `P3-02D-inter-floor-decision-record.md` mục 3: floor identity/level/population snapshot đã có; `elevation_m`/`floor_area_m2` nullable không phải khoảng cách thực; **thiếu** stairs/elevator/luồng di chuyển/lịch sử sử dụng/thông gió/ca bệnh theo tầng; chưa có floor data thật trong Neon; kết luận không đủ dữ liệu hiệu chỉnh inter-floor)*
- [x] Định nghĩa node, edge, adjacency, distance/weight semantics và tránh double-counting. *(23/12/2026 — decision record mục 6 đề xuất Option B chờ approval: node chỉ là floor (building chỉ aggregate); cạnh vô hướng canonical một lần giữa floor kề nhau cùng building theo `(floor_number, floor_id)`, `0 < d_levels <= vertical_radius_levels`, weight `1/d_levels`, `alpha_v`, neighbor prevalence chuẩn hóa, floor `N=0` inert/không vào mẫu số; 7 quy tắc chống double-counting: không building node truyền nhiễm, không trộn mode, một cạnh một lần, aggregate không feedback, synchronous snapshot)*
- [x] So sánh baseline không coupling với phương án inter-floor coupling. *(23/12/2026 — decision record mục 4–5: Option A baseline P3-02C local-only là mặc định/khuyến nghị; Option B vertical cùng building chỉ là đề xuất chờ approval, không cần migration nếu chỉ suy cạnh từ `floors`; Option C inter-building floor/mixed không đưa vào P3-02D vì thiếu dữ liệu và nguy cơ double-counting; bảng so sánh dữ liệu/độ phức tạp/tương thích/rủi ro)*
- [ ] Chỉ triển khai coupling sau khi assumptions, parameters và validation strategy được review/approval. *(kế hoạch 23/12/2026 — decision record mục 7–8, 10: tham số đề xuất `vertical_coupling_alpha >= 0` mặc định 0 (tắt), `vertical_radius_levels` mặc định 1.0 `<= 10.0`, validation/error mapping và test plan; **chưa triển khai code/migration/API** — chờ review/approval; nếu không approval giữ baseline P3-02C)*
- [x] Nếu thiếu dữ liệu, giữ baseline đơn giản và ghi rõ giới hạn. *(23/12/2026 — decision record mục 3.2, 9, 11: không có dữ liệu stairs/elevator/movement/airflow/calibration; baseline P3-02C local-only vẫn là hành vi duy nhất được triển khai; ghi rõ không tuyên bố mô phỏng tiếp xúc thực tế, không dùng `elevation_m`/`floor_area_m2` thay khoảng cách vật lý)*
**Deliverable:** transmission model decision record và implementation nếu được duyệt. *(23/12/2026 — decision record đã viết `P3-02D-inter-floor-decision-record.md`; implementation coupling chưa làm, chờ approval)*

### P3-02E — API and Cesium floor visualization
- [x] Thiết kế API lấy floor list và floor-level population/SIR/risk theo simulation/time step. *(23/12/2026 — thêm `GET /api/v1/simulations/{id}/floors?time_step=&building_id=&region_id=&page=&page_size=` và `GET /api/v1/simulations/{id}/buildings/{building_id}/floor-states?time_step=` trong `routes/floor_results.rs`; floor list trả `FloorResultItem` (floor/building/region, floor_number/kind/label, population snapshot version/status, N/S/I/R, infection_ratio, risk_level, unclassified_reason), thresholds từ `simulation_config`; floor risk `I_f/N_f`, `N_f=0` → `unclassified/zero_population`; building aggregate risk lấy từ `I_b/N_b` của building results (không trung bình tầng); chỉ run completed floor-mode, thiếu/sai mode trả 409 `simulation_not_completed` / `simulation_not_floor_mode`; 400 query sai, 404 thiếu simulation/time step/building/region; OpenAPI 24 paths/68 schemas, 67 `$ref` resolve; `cargo fmt --check`/clippy pass, 107 lib tests pass)*
- [x] UI cho phép chọn building và floor, xem population/S/I/R/risk. *(23/12/2026 — `FloorExplorerPanel.tsx` + `services/floor-results.ts`: chọn building từ danh sách floor results (phân trang đủ trang), gọi floor-states cho building đang chọn, hiển thị tổng công trình N/S/I/R/ratio/risk (`I_b/N_b`) và từng tầng N/S/I/R/ratio/risk, chi tiết floor đang chọn gồm snapshot version/status; run building-mode hiện thông báo không có floor results; frontend `npm test` 44 pass (gồm 6 test helper floor) và `npm run build` pass; chưa kiểm tra tương tác trên trình duyệt thật)*
- [x] Hiển thị floor state trong Cesium bằng floor-aware selection/overlay phù hợp với dữ liệu có thật. *(23/12/2026 — `CesiumViewer.tsx`: overlay label entity tại centroid footprint của building, text tầng + N/S/I/R/risk, properties `buildingId` + `floorId`; click overlay chọn đúng building/floor; đổi building qua map/panel reset floor; panel và overlay chỉ dùng floor results API; Vite dev server khởi động trả HTTP 200 rồi dừng; chưa click thử trên Cesium runtime)*
- [x] Không yêu cầu LOD3: fallback hiển thị bằng floor panel/stacked levels hoặc 2D list khi building chỉ có footprint/extrusion. *(23/12/2026 — panel danh sách tầng xếp trên→dưới và overlay neo centroid từ polygon footprint có sẵn; không đọc/không chờ model LOD3; lỗi hoặc thiếu LOD3 không ảnh hưởng panel/overlay)*
- [x] Nếu có LOD3, mapping floor UI với model metadata chỉ là enhancement; không coi mesh là nguồn population. *(23/12/2026 — không thêm mapping mesh metadata; LOD3 vẫn chỉ là lớp tint building-level; population lấy từ `simulation_floor_states` snapshot của run; UI ghi rõ LOD3 chỉ là lớp hiển thị, không phải nguồn population)*
- [x] Đảm bảo picking trả đúng `building_id` và `floor_id`. *(23/12/2026 — `resolveFloorPick` validate cả hai UUID, test đơn vị pass; click handler xử lý entity có `floorId` trước nhánh polygon; click polygon/LOD3 model reset floor khi đổi building; panel truyền đúng cặp building/floor vào state; chưa có E2E browser click)*
**Deliverable:** API và UI floor-level có fallback. *(23/12/2026 — hoàn tất code/OpenAPI/test/build; giới hạn đã ghi: không có dữ liệu floor/run floor trên Neon live và chưa kiểm tra trực quan/tương tác Cesium trong trình duyệt)*

### P3-02F — Validation and acceptance
- [x] Test building không có floor data vẫn chạy building-level simulation. *(23/12/2026 — `backend/tests/floor_acceptance.rs` mục 6: building `plain` không có floor, `initialize` + `/run` building mode tạo 3 building rows, 0 floor rows, summary mode `building`, results/aggregate/risk-results đọc được, floor endpoints trả 409 `simulation_not_floor_mode`, GET floors coverage `missing`; regression cũ `floor_simulation_api` vẫn pass)*
- [x] Test floor population tổng khớp building population. *(23/12/2026 — `floor_acceptance.rs` mục 2 chấp nhận tổng 90+10+0 = 100 khớp building population 100 và kiểm DB `SUM(simulation_floor_states.population) = 100`; mục 1 từ chối population 21 với tổng floor 20 (`floor_population_mismatch`) và không tạo run row; `floor_api` test readiness/mismatch vẫn pass)*
- [x] Test từ chối floor-mode khi floor data thiếu/không nhất quán. *(23/12/2026 — `floor_acceptance.rs` mục 1: reject `floors: []`, floor ID không tồn tại (`missing_floor_data`), thiếu khai báo floor (`missing floor declaration`), lệch tổng population (`floor_population_mismatch`), snapshot `unverified` (`unverified_floor_data`); tất cả trả 400 và `simulation_runs` không có row; matrix 22 case cũ trong `floor_simulation_api` vẫn pass)*
- [x] Test SIR invariants cho mỗi floor và aggregate building. *(23/12/2026 — `floor_acceptance.rs` mục 3: 15 floor rows + 5 building rows cho 3 floor × 5 step; SQL check 0 row vi phạm S/I/R ≥ 0 và `|S+I+R-N| <= 1e-9+1e-9*N` cho từng floor và building; 0 mismatch aggregate = tổng floor; floor N=0 đứng yên; unit test `floor_sir` và `floor_simulation_api` vẫn pass)*
- [x] Test deterministic time-step behavior với cùng input/config. *(23/12/2026 — `floor_acceptance.rs` mục 4: hai run riêng với cùng input/config khớp exact toàn bộ 15 floor rows và 5 building rows (time, S, I, R); `/run` replay cùng config trả 200 `idempotent_replay=true`; test radius 100 vs 5000 trong `floor_simulation_api` vẫn xác nhận floor mode không coupling)*
- [x] Test risk aggregation dùng tổng infected / tổng population. *(23/12/2026 — `floor_acceptance.rs` mục 5: building A có floor 1/90 low và 2/10 high; building risk từ 3/100 = 0.03 → low (không phải trung bình không trọng số 0.1056 → medium hay max floor high); đối chiếu `risk-results` và `floor-states` ở step 0/1 theo công thức `I_b/N_b`; `floor_results_api` test threshold override vẫn pass)*
- [x] Test API/UI selection và fallback khi không có LOD3. *(23/12/2026 — `floor_results_api` kiểm API floor list/floor-states, lọc/pagination/selection; `frontend/src/services/floor-results.test.ts` thêm 3 test (47 frontend tests pass) cho tải đủ trang floor results, từ chối page thiếu, URL/consistency/409 của floor-states, kèm test cũ cho `resolveFloorPick` UUID, default floor, stack order, zero-pop unclassified; `npm run build` pass; panel/overlay đọc API không cần LOD3; lưu ý chưa có E2E click/visual trên trình duyệt Cesium)*
- [x] Ghi rõ limitations; không tuyên bố mô phỏng chính xác tiếp xúc thực tế nếu thiếu dữ liệu. *(23/12/2026 — `ANSWERS.md` mục P3-02F ghi rõ baseline local-only không coupling, không có stairs/elevator/airflow/movement, risk-v1 không phải ngưỡng y tế, không suy population từ geometry/LOD3, không auto-rebalance, chưa có floor data live/E2E trình duyệt; decision record P3-02D giữ nguyên coupling chờ approval)*
**Deliverable:** acceptance report và tài liệu sử dụng. *(23/12/2026 — acceptance report + hướng dẫn sử dụng + limitations đầy đủ trong `ANSWERS.md` mục P3-02F; `floor_acceptance` integration 1 pass; frontend 47 tests pass; backend 107 lib tests pass; build pass; không commit/push)*

### P3-02G — Minimal reproducible demo with synthetic data (bổ sung để hoàn thiện MVP)
**Mục tiêu:** có thể mở ứng dụng, nạp một kịch bản floor-level tự tạo, chạy SIR theo thời gian và quan sát kết quả theo tầng trên bản đồ 3D. P3-02G là demo/engineering acceptance, không biến dữ liệu giả thành dữ liệu nghiên cứu thực tế.

**Nguyên tắc dữ liệu synthetic**
- [x] Tạo fixture riêng `data/floors/floor-synthetic-demo.json` theo đúng schema import hiện tại; 2 building trong AOI × 3 floor, population building 40/30 khớp chính xác tổng floor 40/30. *(23/12/2026 — commit `fa4e030`; dữ liệu 100% synthetic, source_reference có prefix `SYNTHETIC:`, seed `20261223`, không đo đạc/không suy từ geometry; chưa import vào Neon)*
- [ ] Dữ liệu population, initial infected/recovered và mọi số liệu kịch bản phải được sinh mới bằng quy tắc deterministic, cố định seed; không sao chép/đảo ID hay giả làm số liệu khảo sát.
- [ ] Đặt `source_type: "other"` và `source_reference` bắt đầu bằng `SYNTHETIC:`; ghi rõ trong notes/README rằng population và epidemic seeds là giả lập, không đo đạc, không suy từ footprint/height/floor area/LOD3.
- [ ] Giữ fixture synthetic tách khỏi dữ liệu raw/production; không tự động import vào Neon hoặc môi trường dùng cho phân tích thực. Chỉ chạy trên local/dev DB bằng thao tác opt-in rõ ràng.
- [ ] Bổ sung data dictionary ngắn: building/floor IDs được liên kết với footprint AOI nào, population, initial I/R, seed, quy tắc tạo dữ liệu, mục đích và giới hạn sử dụng. Không gán nhãn verified cho synthetic data như thể đã được khảo sát; nếu API yêu cầu trạng thái verified để chạy demo, chỉ xác nhận đây là **demo fixture review**, không phải xác minh dân số thực.

**Luồng demo end-to-end**
- [ ] Viết hướng dẫn/command có thể lặp lại: reset fixture ở local/dev → import floor fixture → review/verify demo snapshots → kiểm tra readiness và tổng population → initialize floor-mode với initial infected tường minh → chạy simulation → truy vấn floor results.
- [ ] Dùng ít nhất 1 floor có initial infected > 0 và 1 floor không có infected ban đầu để người xem nhận biết đường cong S/I/R theo thời gian; không bật inter-floor coupling trong baseline.
- [ ] Kiểm tra dữ liệu kết quả: S+I+R=N ở mọi floor/time step; building aggregate bằng tổng các floor; risk building = tổng I / tổng N; chạy lại cùng fixture/config cho kết quả deterministic.
- [ ] Thêm browser E2E hoặc checklist manual có bằng chứng cho các thao tác thực: mở Floor Explorer, chọn building, chọn floor, đổi time step, xem N/S/I/R/risk và click overlay Cesium để xác nhận đúng building_id/floor_id. Ghi rõ môi trường, commit, kết quả; không đánh dấu hoàn tất chỉ dựa trên unit test/build.
- [ ] Nếu Cesium overlay label hiện tại chưa đủ trực quan để chứng minh “theo tầng”, bổ sung **floor-stack visualization** tối thiểu: các dải/khối tầng xếp theo floor_number trên footprint/extrusion, tô màu theo floor risk và pick được floor_id. Chiều cao tầng mặc định (ví dụ 3 m) chỉ là tham số hiển thị synthetic, phải gắn nhãn “visual estimate”, không ghi ngược vào elevation_m/floor_area_m2 và không tham gia tính lây nhiễm. Nếu không có chiều cao/geometry phù hợp, giữ Floor Explorer dạng danh sách và ghi rõ giới hạn; không bịa hình học thực.
- [ ] Bổ sung **dynamic floor-risk visualization** trên Cesium cho demo: mỗi floor được biểu diễn bằng một dải/khối riêng trong floor stack (chỉ là schematic display, không tuyên bố là LOD3/geometry kiến trúc thật); màu từng tầng được tính từ `infection_ratio = I_f/N_f` tại `time_step` đang chọn. Dùng legend/ngưỡng hiển thị cố định, công khai và có thể cấu hình trong demo (đề xuất: `N=0` → xám/unclassified; `I/N = 0` → xanh; `0 < I/N < 0.05` → vàng nhạt; `0.05 <= I/N < 0.15` → cam; `I/N >= 0.15` → đỏ). Đây chỉ là ngưỡng trực quan hóa demo, không phải phân loại y tế hay ngưỡng dịch tễ đã hiệu chỉnh.
- [ ] Khi người dùng đổi time step/timeline, cập nhật đồng bộ S/I/R/N, infection ratio và màu floor; không thay đổi hình học/chiều cao theo mức độ lây nhiễm. Building summary tiếp tục dùng aggregate `I_b/N_b`, không lấy màu/risk tầng cao nhất làm risk building.
- [ ] Picking/click vào một dải tầng phải trả đúng `building_id` + `floor_id`, đồng bộ floor được chọn trong Floor Explorer; panel và Cesium phải hiển thị cùng `simulation_id` và `time_step`. Có trạng thái rõ cho floor `N=0` hoặc thiếu kết quả (unclassified/neutral), không tự gán màu risk.
- [ ] Nếu thiếu floor elevation/height thực, dùng chiều cao hiển thị mặc định (ví dụ 3 m/tầng) chỉ cho schematic stack, đánh dấu “visual estimate / synthetic display”; không ghi vào `elevation_m`/`floor_area_m2`, không dùng trong khoảng cách hoặc công thức lây nhiễm. Không có footprint/extrusion phù hợp thì fallback Floor Explorer list và ghi rõ không có 3D floor stack.
- [ ] Cập nhật `README.md` và `data/floors/README.md`: phân biệt rõ building-level spatial SIR, floor-mode local-only SIR, dữ liệu synthetic demo và dữ liệu thực cần thu thập; thêm một đường dẫn quick-start tới fixture.
- [ ] Lập acceptance evidence gọn trong `ANSWERS.md` mục P3-02G: fixture checksum/seed, số building/floor, tổng population, simulation_id, số time steps, kết quả invariant, browser evidence và limitations.

**Tiêu chí hoàn thành tối thiểu**
1. Một người mới clone repo có thể chạy một kịch bản synthetic floor-mode từ đầu đến cuối mà không cần dữ liệu dân số thật.
2. Bản đồ 3D chọn được building/floor và hiển thị được trạng thái/risk của floor; nếu dùng floor-stack giả lập thì phải chú thích rõ đó là hình học hiển thị, không phải LOD3.
3. Có time-series S/I/R và aggregate nhất quán, tái lập được.
4. Không thay đổi building-level SIR; không bật inter-floor coupling; không ghi dữ liệu synthetic vào production.
5. README và báo cáo nêu rõ đây là prototype học thuật, không phải dự báo dịch tễ/y tế.

**Không thuộc MVP tối thiểu:** hiệu chỉnh beta/gamma bằng ca bệnh thật, airflow/stairs/elevator/contact network, inter-floor/inter-building coupling, population inference từ hình học, LOD3 cho toàn AOI. Các phần này chỉ mở lại khi có dữ liệu và approval riêng.

**Deliverable:** fixture synthetic có provenance + hướng dẫn chạy demo + browser acceptance evidence + cập nhật README/ANSWERS.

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
- Floor population source: dữ liệu thực cần nguồn và review; synthetic values chỉ được tạo riêng cho demo/test, phải gắn nhãn rõ và không được dùng như dữ liệu production/nghiên cứu.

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
- [x] Có domain model floor gắn với building ID, có convention và provenance. *(23/12/2026 — migration `20261223000000_create_floor_domain.sql` + integrity migration `20261223000001`; `floors.building_id` FK, unique `(building_id, floor_number)`, snapshot append-only có `source_type`/`source_reference`/`version`; `floor_api` test convention/provenance/coverage pass)*
- [x] Population floor được nhập/cung cấp rõ nguồn; không suy từ geometry/LOD3. *(23/12/2026 — API floor ingestion bắt buộc provenance, snapshot verified mới dùng cho floor mode; `floor_acceptance`/`floor_simulation_api` reject snapshot thiếu/unverified; UI ghi rõ LOD3 không phải nguồn population; không có code suy population từ geometry/model)*
- [x] Tổng population floor được kiểm tra với building population; mismatch không được tự sửa. *(23/12/2026 — `floor_acceptance.rs` reject lệch 20 vs 21 với lỗi `floor_population_mismatch` và không tạo run; `floor.rs` so khớp chính xác, không tolerance/rebalance; test `floor_api` readiness pass)*
- [x] Floor SIR có state theo simulation/time step và invariants được kiểm thử. *(23/12/2026 — `simulation_floor_states`/`simulation_floor_results`; `floor_acceptance.rs` kiểm 15 floor rows/5 step, conservation từng floor/building, aggregate = tổng floor, floor N=0 inert; unit test `floor_sir` pass)*
- [x] Building-level SIR hiện tại vẫn hoạt động với building không có floor data. *(23/12/2026 — `floor_acceptance.rs` mục 6 và regression `floor_simulation_api`: building mode initialize/run/results/aggregate/risk hoạt động với 0 floor rows; floor endpoints trả 409)*
- [x] Aggregate building state/risk từ floor states có công thức xác định. *(23/12/2026 — aggregate building = tổng S/I/R floor theo từng bước; risk building = `I_b/N_b` từ building results, không trung bình tầng; `floor_acceptance.rs` mục 5 với 3/100 low vs floor mean 0.1056; `floor_results_api` pass)*
- [x] Transmission assumptions được tài liệu hóa; coupling liên tầng chỉ triển khai sau approval. *(23/12/2026 — `P3-02C-floor-sir-spec.md` baseline local-only; `P3-02D-inter-floor-decision-record.md` đề xuất Option B chờ approval, chưa có code/migration coupling; floor mode không gọi adjacency)*
- [x] API/UI cho phép xem floor-level data và fallback khi không có LOD3. *(23/12/2026 — API `/floors` + `/floor-states`; `FloorExplorerPanel` stacked/2D list và overlay centroid footprint; frontend 47 tests + build pass, backend integration pass; chưa kiểm tra visual/click Cesium trên trình duyệt thật)*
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


### P3-02G implementation status — PR #91

**Implementation draft (23/12/2026):**
- Added `scripts/demo/run_floor_synthetic_demo.mjs`: loopback API + loopback `DATABASE_URL` guards (prevents Neon/remote writes); synthetic provenance check; fixture import; version-1 snapshot demo review; exact population readiness validation; deterministic per-floor initial seeds; floor-mode initialization; 30-step SIR run; simulation summary output.
- Added Cesium schematic floor bands for the currently selected building. Band color is recalculated from the selected time step's `I_f/N_f`; bands use ordinal stack positions to avoid overlap for mezzanine floor numbers; click properties carry `buildingId`, `floorId`, `simulationId`, and `timeStep`.
- Added demo-only palette helper/tests and a visible legend: green (0), yellow ((0, 0.05)), orange ([0.05, 0.15)), red ([0.15, 1]), grey (unclassified).
- Documented the local-only demo runner and synthetic-data limitations in root `README.md` and `data/floors/README.md`.

**Validation is still pending:** this implementation was authored through GitHub file operations; no local Rust/Node toolchain or browser session was available in the authoring environment. Do not tick the P3-02G end-to-end, deterministic runtime, Cesium picking, timeline visual, or final acceptance checkboxes until PR CI and local browser acceptance have produced evidence. PR: https://github.com/kakashianh/labs/pull/91


### P3-02G — Neon single-branch deployment decision (23/12/2026)

**Runtime target approved:** use the existing Neon project `gis-3D`, existing `production` branch and `neondb` database only. Do not create a Neon project, branch, or database. Do not require a local PostgreSQL instance or local API for the user workflow.

**Live Neon read-only inventory (MCP; no writes performed):** 1 region, 387 buildings, 387 staging buildings, 1 building model asset, 1 completed building-mode simulation, 30 building states, 1,230 building results; floor and floor-population tables currently have 0 rows. Eight SQLx migrations are recorded. Existing building-level data must remain untouched.

**Critical correction:** both IDs in `floor-synthetic-demo.json` ( `5e372bf2-7abd-4ecc-b830-e64101a69f3f` and `00dc8ba2-2348-430a-8236-fece766c857f`) already exist in Neon and refer to real OSM buildings (`way/184065664`, `way/188584199`). They MUST NOT be used for synthetic floor data. The previous fixture's “separate synthetic data” assumption was incorrect.

**Required implementation before any demo write:**
1. Provision two dedicated synthetic building records under a dedicated synthetic region, with new UUIDs and collision-proof external IDs prefixed `synthetic:p3-02g:<run-id>:`; geometry must be explicitly schematic and not copied into the real-building identities.
2. Keep all floor and population provenance prefixed `SYNTHETIC:`; do not represent synthetic population as surveyed/real-world verified. If the existing floor-mode API requires `verified`, document this as a demo-fixture review state and never reuse it as evidence of real population verification.
3. Tag every demo run with a unique run/request ID and retain an explicit mapping of synthetic region/building/floor IDs. All cleanup must be opt-in and scoped by that exact run ID; no broad DELETE, TRUNCATE, reset, migration rollback, or mutation of real building rows.
4. Runner must target the deployed API URL and existing Neon connection configured by the deployment. It must fail closed unless the operator explicitly enables a synthetic write and the preflight confirms the dedicated synthetic namespace is empty/consistent. No localhost-only requirement and no local DATABASE_URL requirement.
5. Before enabling writes, add automated tests for idempotency, duplicate run rejection, partial failure handling, referential integrity, and proof that the 387 existing buildings and completed simulation remain unchanged.

**Current status:** PR #91's runner is still local-only and its fixture IDs are unsafe for Neon because they point to real buildings. Do not run that runner against Neon. No Neon data has been inserted/updated/deleted as part of this inspection. The PR must be revised to implement the dedicated synthetic region/building provisioning path before runtime acceptance; CI/browser acceptance remains pending.


**Backend security and CI findings (23/12/2026):**
- The API's current `AuthUser` extractor is explicitly a placeholder: it accepts every request as `dev-user` with `admin` role. Therefore, it is NOT an authorization boundary. Do not add a public write/provisioning endpoint that relies on this extractor.
- Safe implementation direction: a dedicated demo-provisioning route must be disabled by default and require a separate deployment secret (for example `P3_02G_PROVISIONING_TOKEN`) supplied only to the one-off runner; compare the request token in constant time, validate the exact `synthetic:p3-02g:<run-id>:` namespace, and keep all provisioning writes in a transaction. The browser must never receive this secret. If deployment cannot securely inject this secret, stop before enabling the route.
- CI run `51288712850` showed the frontend job and Rust unit/Clippy/build job passing, but the Axum integration job failed in `floor_results_api`: the test generated random UUIDs for two buildings, then assumed the lexicographically first UUID belonged to the building with population 12. The failure observed population 10 vs expected 12. This is a nondeterministic test-fixture ordering bug, not evidence of a production simulation regression.
- PR #91 now includes a test correction that selects the expected floor result by `building_a` identity instead of assuming random UUID sort order (commit `cffb1d98f0021fea9353bb18c4a8f70a9678a9ec`). Re-run CI and verify this job before proceeding.
- No Neon writes were performed. The current public API has no dedicated synthetic-region/building provisioning operation; do not attempt to repurpose the floor-import endpoint because it requires pre-existing building IDs.


### P3-02G implementation update — Neon-only provisioning (23/12/2026)

**Implemented in PR #91 (code changes only; no Neon writes):**
- Added migration `20261223000002_p3_02g_synthetic_demo_identity.sql`: supports `osm_type='synthetic'` with NULL OSM IDs, requires a dedicated `synthetic_demo_run_id`, and stores each run's exact request payload in `p3_02g_demo_runs`. Existing `way`/`relation` records are not rewritten.
- Added protected internal API routes:
  - `POST /api/v1/internal/p3-02g/synthetic-demo/provision`
  - `DELETE /api/v1/internal/p3-02g/synthetic-demo/runs/:run_id`
- Both routes are disabled unless the API deployment has `P3_02G_PROVISIONING_TOKEN` configured (minimum 32 characters); they do not rely on the placeholder `AuthUser` extractor. Token is compared without early-exit byte comparison.
- Provisioning is one transaction: one schematic synthetic region, two synthetic buildings with collision-proof run-scoped external IDs, three floors per building, and explicitly `SYNTHETIC:P3-02G:<run-id>` population snapshots. The fixture snapshots are marked verified only as a demo-fixture review, with notes stating they are fictional and not measured.
- Provisioning is idempotent for the same run ID and exact request payload. Reusing a run ID with a different payload returns conflict. Partial/inconsistent existing runs are rejected rather than silently repaired.
- Cleanup requires the same secret and exact run ID. It deletes only the run's floor simulation and owned snapshots/floors/buildings/region; it refuses cleanup if another simulation references those synthetic floors.
- Reworked `scripts/demo/run_floor_synthetic_demo.mjs`: it requires a deployed HTTPS API, stable `P3_02G_RUN_ID`, center coordinates, and the provisioning secret; it has no `DATABASE_URL` or direct database connection. The floor-mode initialization request reuses the run ID for idempotent replay and skips a simulation already completed.
- Removed the two real Neon building UUIDs from `data/floors/floor-synthetic-demo.json`; it now carries only synthetic floor/population template values.
- Updated the floor README and DB README with the synthetic namespace, security requirements, deployment prerequisites, and run-scoped cleanup.

**Still pending before any production write/demo:**
1. Review the migration and Rust route implementation; run the backend tests when requested (CI/CD checks are intentionally deferred per user instruction).
2. Deploy the migration to the existing Neon `production` branch and deploy the API with the provisioning secret configured only in the server environment. Do not create a new Neon branch/database.
3. Confirm the deployed API version and token configuration without exposing the secret; only then run the trusted one-off runner with an operator-selected schematic center and stable run ID.
4. Verify counts and invariants before/after: existing 387 OSM buildings and the completed building-level simulation remain unchanged; new data must be exactly 1 synthetic region, 2 synthetic buildings, 6 floors, and 6 snapshots for the run.
5. Browser acceptance: load the returned simulation ID, verify floor selection and time-step color changes in Cesium.
6. Cleanup is available but opt-in; retain demo data unless the exact run ID is explicitly selected for cleanup.

**Current safety state:** no migration has been applied to Neon, no synthetic rows have been written, no cleanup has been executed, and PR #91 remains unmerged. CI/CD is not a current acceptance gate; backend test and runtime evidence remain separate pending work.


### P3-02G review remediation — PR #91 (23/12/2026)

**Changes made after source review:**
1. Synthetic population snapshots are now persisted as `unverified`. Floor readiness and floor-mode initialization have a narrowly scoped synthetic-fixture path: it accepts those snapshots only when the building has a non-null `synthetic_demo_run_id`, snapshot status remains `unverified`, and snapshot provenance exactly equals `SYNTHETIC:P3-02G:<that-run-id>`. The API reports `readiness_basis: synthetic_demo_fixture`; no database verification status is rewritten and ordinary OSM buildings still require `verified` snapshots.
2. The backend's two population profiles are explicitly the canonical demo values; `floor-synthetic-demo.json` is a parity manifest. The runner now compares every returned floor population in order, as well as floor count and building total, and fails closed on any mismatch. Idempotent provisioning replay now checks all three floors per building and each version-1 snapshot's population, `unverified` status, and exact run-scoped provenance before returning success.
3. Cleanup preflight now checks external references through both `simulation_building_states` and `simulation_building_results`, and both floor state/result tables. It also rejects a run-owned floor simulation that contains any non-owned building or floor.

**Still not verified:** no Rust compile, backend test, SQL migration execution, deployed API call, Neon write, or browser acceptance has been performed as part of these source edits. CI/CD remains deferred as requested. These changes are not approval to deploy or run the demo against Neon.

**Safety remains unchanged:** use only the existing Neon `gis-3D/production/neondb`; no new branch/database; no migration applied; no demo rows written; no cleanup executed; PR #91 remains open and unmerged.
