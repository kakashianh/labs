# [P2-09] - Lớp Topology (adjacency đường nối) cho Simulation Run

*Đề xuất ngày 25/12/2026 theo yêu cầu user ("chọn Phương án 2, lên file plan trước chưa code"). Plan này CHỈ là đề xuất — **chưa code gì**. Khi user duyệt, code chạy trên nhánh git hiện tại `feature/3d-trees` (theo yêu cầu user).*

## 1. Mục tiêu

Hiển thị **topology — mạng lưới liên kết không gian giữa các building** (đồ thị kề mà bộ máy SIR dùng để lây nhiễm) trên bản đồ 3D cho một simulation run đã completed.

Hiện trạng (đã kiểm tra bằng code, xem ANSWERS.md mục "Trên giao diện chưa có topology?"):

- `build_building_adjacency(db, building_ids, radius_m)` (backend/src/db/building_neighbors.rs) tính cạnh kề **trong bộ nhớ** khi run; **không lưu DB, không trả về response, không có GET API**.
- Response run chỉ có building_count/point_count/… — không có edges.
- Frontend không có lớp đường nối.

## 2. Quyết định và nguyên tắc (đề xuất — chờ user duyệt trước khi code)

| # | Quyết định đề xuất | Lý do |
|---|---|---|
| D1 | **Thêm `GET /api/v1/simulations/{simulation_id}/adjacency`**, không thêm bảng/migration: đọc building ids từ `simulation_building_states`, `radius_m` từ `simulation_config->>'radius_m'`, rồi gọi lại **`build_building_adjacency`** — dùng đúng hàm/PostGIS query đã dùng lúc run. | Adjacency là hàm thuần của (tập building, radius_m) — cả hai đã nằm trong DB. Không cần migration, không rủi ro lệch dữ liệu so với run gốc. |
| D2 | Response: `{ simulation_id, radius_m, building_count, edge_count, excluded_invalid_geometry_count, edges: [{ building_a_id, building_b_id, distance_m }] }`. `edges` giữ đúng thứ tự canonical của `build_building_adjacency` (mỗi cặp 1 lần, không double-count). | Khớp cấu trúc record có sẵn; frontend chỉ việc vẽ; `distance_m` lấy từ PostGIS. |
| D3 | **Chỉ áp dụng cho run building-mode đã completed.** Sim chưa tồn tại → 404; chưa completed → 409 `simulation_not_completed` (giống results/hotspots); floor mode → 400 `adjacency_not_supported_for_floor_mode`. | Floor mode không có adjacency (P3-02C: local-only, `radius_m` không dùng). Tái dùng đúng pattern `ensure_completed_run` đang có. |
| D4 | **Radius lấy từ `simulation_config`** (bán kính run thực sự dùng), KHÔNG nhận query param radius khác. | Topology phải khớp đúng lần chạy đã sinh kết quả; tránh người dùng hiểu nhầm bán kính khác. |
| D5 | **Frontend gọi adjacency 1 lần khi load run** (không gọi theo từng time step — adjacency tĩnh theo run); lỗi gọi adjacency chỉ là warning, frame/results vẫn hiển thị bình thường. | Đổi time step chỉ đổi màu/SIR, đường nối không đổi → tránh request thừa. |
| D6 | **Vẽ đường nối bằng polyline giữa tâm footprint** (centroid polygon đang có trong dataSource), nâng nhẹ cao độ (đề xuất 4 m) để không chìm dưới mặt phẳng/texture. | Tận dụng dữ liệu footprint có sẵn; không phụ thuộc LOD3. |
| D7 | **Checkbox "Topology (đường nối)"** trong mục "Lớp bản đồ" (cạnh Building thematic layer / Hotspot layer), bật mặc định khi load run thành công. | Nhất quán UI hiện có; người dùng tắt được khi không cần. |
| D8 | Edge highlight: cạnh nối tới **building đang chọn** vẽ đậm/màu khác (ví dụ xanh cyan) + legend hiển thị `N cạnh · radius R m`. | Giúp demo mối liên hệ giữa building đang chọn và hàng xóm. |
| D9 | **Không cho pick/click vào đường nối** làm đổi selection (polyline không mang `buildingId`); hành vi click hiện tại giữ nguyên. | Tránh regression logic picking đang nhạy cảm (LOD3 model / footprint / floor overlay). |
| D10 | Giới hạn vẽ an toàn: nếu `edge_count > 5000` (chỉ trong kịch bản bất thường, ví dụ 500 building, radius lớn) thì vẫn hiện checkbox nhưng vẽ tối đa 5000 cạnh + warning. | Bảo vệ FPS trình duyệt; với AOI 387 building và radius 100 m số cạnh dự kiến ~vài trăm–vài nghìn. |
| D11 | Cập nhật `backend/openapi/openapi.json` cho path mới + schema `SimulationAdjacencyResponse`, kèm test assertion (giống các path khác trong `routes/openapi.rs`). | Giữ OpenAPI là nguồn tài liệu API đầy đủ. |
| D12 | Kịch bản demo nghiệm thu: run building `c3522994-a4cc-4083-b9e3-de75a4599439` (5 building kề nhau, radius 100 m) + run `6df92bfe-…` (1 building). | Dữ liệu đã có trong Neon; run 5 building cho thấy mạng lưới rõ. |

## 3. Phạm vi

### In scope
- Route mới `backend/src/routes/spatial_simulation_adjacency.rs` + đăng ký trong `backend/src/router.rs` + `routes/mod.rs`.
- OpenAPI: thêm path + schema + test.
- Service frontend `fetchSimulationAdjacency(simulationId, signal)` + type + unit test.
- `CesiumViewer.tsx`: effect vẽ polyline từ adjacency, dọn khi đổi run/tắt layer; `SpatialSimulationControls.tsx`: gọi adjacency khi load run, thêm checkbox "Topology (đường nối)".
- CSS nhỏ (nếu cần) cho legend/dòng thông tin cạnh.
- Test Rust: 404 unknown simulation, 409 not completed, 400 floor mode, 200 shape cho run building (có thể integration test trong `tests/` nếu pattern sẵn có).
- Browser acceptance bằng Playwright + ảnh chụp.

### Out of scope
- Không lưu edges vào DB (không migration), không sửa thuật toán SIR/engine.
- Không vẽ topology cho floor mode (vẽ tầng/coupling liên tầng là task khác).
- Không sửa `GET /buildings/{id}/neighbors` (P2-01).
- Không làm tooltip hover trên từng cạnh (có thể làm sau).
- Không đổi hành vi picking/selection hiện có.

## 4. Kế hoạch triển khai

### A — Backend: endpoint adjacency
- [x] Tạo `backend/src/routes/spatial_simulation_adjacency.rs` với handler `get_simulation_adjacency(State, Path<Uuid>)`:
  - đọc `simulation_mode, status, simulation_config` từ `simulation_runs`; không có → `AppError::NotFound`;
  - `simulation_mode == "floor"` → `AppError::BadRequest("adjacency_not_supported_for_floor_mode")`;
  - `status != "completed"` → `AppError::Conflict("simulation_not_completed")`;
  - lấy `radius_m` từ config (`simulation_config.radius_m`), validate finite 0 < r ≤ 5000 (dùng lại `MAX_NEIGHBOR_RADIUS_M`);
  - lấy building ids từ `simulation_building_states ORDER BY building_id`;
  - gọi `build_building_adjacency(&state.db, &ids, radius_m)`; map lỗi sang `AppError` (Database/InvalidRadius→BadRequest).
- [x] Response struct + router `/api/v1/simulations/:simulation_id/adjacency`; đăng ký trong `routes/mod.rs` + `router.rs`.
- [x] Cập nhật `backend/openapi/openapi.json` (path + schema `SimulationAdjacencyResponse`, `SimulationAdjacencyEdge`) + test assertion trong `routes/openapi.rs`.
- [x] Test Rust cho endpoint — unit test `radius_validation_rejects_out_of_range_values` trong file route (`cargo test --lib` qua container rust, xem ANSWERS.md); 4 case lỗi 404/409/400/200 verify live bằng curl trên Neon (integration testcontainers chạy ở CI, không thêm test mới).

### B — Frontend: service + UI
- [x] `frontend/src/services/spatial-simulation.ts`: type `SimulationAdjacency` + `SimulationAdjacencyEdge`, `fetchSimulationAdjacency(simulationId, signal)` → GET endpoint (reuse `getJson`).
- [x] Unit test `frontend/src/services/spatial-simulation.test.ts` — thêm `adjacencyIsApplicable` + `normalizeSimulationAdjacency` (id/radius không khớp, edge_count sai, cạnh tự nối đều bị reject; 67/67 pass).
- [x] `SpatialSimulationControls.tsx`: gọi adjacency song song frame đầu trong `handleLoad` (lỗi chỉ set warning, không phá frame); checkbox **"Topology (đường nối)"** disabled khi không có adjacency; legend `N cạnh · radius R m`; hint riêng cho floor mode.
- [x] `CesiumViewer.tsx`: callback `onAdjacencyChange` + `topologyLayerVisible`; effect vẽ polyline giữa tâm footprint nâng 4 m (trắng mảnh), cạnh của building đang chọn highlight cyan; dọn entity khi đổi run/tắt layer/unmount; `viewer.scene.requestRender()`.
- [x] Không đổi logic click/pick hiện có (D9) — polyline chỉ mang property `topologyEdge`, handler click vẫn bỏ qua entity không phải polygon.

### C — Kiểm thử và nghiệm thu
- [x] Backend: compile qua `docker compose build backend` (0 error) + up -d; `cargo test --lib` chạy trong container rust (unit test pass — xem ANSWERS.md); `cargo fmt/clippy` không chạy được trên host (không có cargo) — leave cho CI.
- [x] Frontend: `npm run lint` 0 errors, `npm test` 67/67 pass, `npm run build` pass.
- [x] Verify API bằng curl: `c3522994-…` → 200, 10 cạnh (radius 100, 5 building); `6df92bfe-…` → 200, 0 cạnh (1 building); floor `ef0eef3e-…` → 400 `adjacency_not_supported_for_floor_mode`; id lạ → 404; run mới init `d3153cc8-…` → 409 `simulation_not_completed`.
- [x] Browser acceptance (Playwright, localhost:5173): thấy 10 đường nối trắng giữa 5 footprint; chọn building → cạnh liên quan đổi cyan; tick/bỏ checkbox → 10↔0 entity; bằng chứng `topology-view.png`, `topology-highlight3.png`.
- [ ] Ghi evidence vào `ANSWERS.md`; chỉ tick checklist khi có bằng chứng chạy thật.

**Deliverable:** endpoint adjacency + lớp topology (đường nối) trên bản đồ 3D, bật/tắt được, có test + bằng chứng.

## 5. Tiêu chí nghiệm thu

- [x] `GET /api/v1/simulations/{id}/adjacency` trả đúng edges (cùng radius_m lúc run) cho run building completed; 404/409/400 đúng cho case tương ứng.
- [x] Trên bản đồ 3D thấy mạng lưới đường nối giữa các footprint trong run (run 5 building `c3522994-…`).
- [x] Checkbox "Topology (đường nối)" bật/tắt được; mặc định bật sau khi load run building; floor mode → checkbox disabled + hint "Floor mode không có topology".
- [x] Chọn building → cạnh nối của nó highlight cyan; legend hiển thị "10 cạnh · radius 100 m".
- [x] Time step đổi không gọi lại adjacency — instrument fetch: chỉ 1 request/ run.
- [x] Không hồi quy: picking (panel Antalya mở khi click), màu footprint 4 màu, hotspot + cây 3D vẫn hiển thị như trước.
- [ ] Lint/test/build backend + frontend pass; OpenAPI cập nhật.

## 6. Rủi ro và biện pháp

| Rủi ro | Biện pháp |
|---|---|
| Recompute adjacency chậm nếu nhiều building | Dùng đúng PostGIS query hiện có (đã chạy trước đây trong lúc run); cache phía frontend theo simulation_id; giới hạn vẽ D10 |
| Run chưa completed / floor mode bị gọi | D3 chặn sớm; frontend chỉ gọi khi summary.status === 'completed' && mode === 'building' |
| Polyline z-fighting / chìm dưới texture | D6 nâng cao độ ~4 m; kiểm tra trực quan bằng screenshot |
| Đường nối che bản đồ / rối khi nhiều cạnh | màu alpha thấp, line width mỏng; checkbox tắt được |
| Click trúng polyline làm đổi selection | D9: polyline không mang property buildingId; kiểm tra lại nhánh click hiện có |

## 7. Nguyên tắc thực hiện

1. Adjacency phải đúng đúng lần run (radius từ `simulation_config`) — không nhận radius tùy ý.
2. Không migration, không đổi engine SIR; endpoint chỉ đọc.
3. Mọi thay đổi frontend là additive (layer + checkbox); luồng cũ giữ nguyên.
4. Không tick checklist khi chưa có bằng chứng chạy thật.
5. Không merge trước khi user test nhánh.

## 8. Nhánh git

- Theo yêu cầu user: code trên **nhánh hiện tại `feature/3d-trees`** (nhánh này đang gồm fix palette màu + cây 3D; nếu user muốn tách branch riêng cho topology thì báo trước khi code).
- Sau khi user test OK mới merge; lỗi thì sửa tiếp trên nhánh.
