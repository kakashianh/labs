# [P3-02H] - UI tạo Floor-mode Run (Floor Run Builder)

*Đề xuất ngày 24/12/2026 theo yêu cầu user ("tạo plan.md mới theo đề xuất của bạn"). Plan này CHỈ là đề xuất — chưa code gì. Khi user duyệt, code bắt đầu trên nhánh git riêng để user test trước khi merge (xem mục 8).*

## 1. Mục tiêu

Hiện tại floor-mode simulation chỉ tạo được bằng API thủ công (`POST /api/v1/simulations/initialize-floor`) — UI không có nút nào, dẫn tới người dùng tạo run qua panel "Tạo mô phỏng mới" thì luôn ra run `building` và FloorExplorerPanel báo "Run này ở chế độ building".

Mục tiêu: thêm chọn mode **Floor** vào luồng tạo mô phỏng trên UI, cho phép nhập seed S/I/R **từng tầng**, gọi `initialize-floor`, và **tự load run vừa tạo** để FloorExplorerPanel hiển thị floor mode ngay.

## 2. Quyết định và nguyên tắc (đề xuất — chờ user duyệt trước khi code)

| # | Quyết định đề xuất | Lý do |
|---|---|---|
| D1 | **Population từng tầng là read-only**, lấy từ latest verified snapshot (`GET /api/v1/buildings/{id}/floors`). UI KHÔNG cho sửa population. | Population phải có provenance + verified (nguyên tắc P3-02); cho sửa trên UI sẽ phá chuỗi provenance và cần thêm snapshot version. |
| D2 | **Building population hiển thị = tổng các tầng, read-only, tự tính client-side** (kiểm tra khớp trước khi submit). | Đúng invariant exact-sum của backend; không auto-rebalance. |
| D3 | **Seed tường minh từng tầng:** mỗi floor có ô `Initial infected` (bắt buộc, ≥ 0) và `Initial recovered` (tuỳ chọn, mặc định 0). `initial_s` = population − I − R do backend tự tính. Không có seed cấp building. | Khớp chặt schema `initialize-floor` (D3–D5 trong P3-02C spec); tránh auto-split bị cấm. |
| D4 | **Chỉ chọn được building đã có floor data verified.** Building trong vùng chọn mà thiếu floor/snapshot unverified → hiện trạng thái + lý do (missing/unverified/mismatch) và loại khỏi danh sách gửi đi; không tự điền. | Đúng behavior `missing_floor_data`/`unverified_floor_data` của backend; tránh submit chắc chắn 400. |
| D5 | **Mode selector: Building (mặc định) / Floor** ở đầu form tạo mô phỏng. Building mode giữ nguyên 100% hành vi hiện tại. | Additive, zero-rISK cho luồng cũ. |
| D6 | **`radius_m` ẩn/vô hiệu ở floor mode** (backend không dùng, vẫn validate 0<r≤5000). | Tránh hiểu nhầm là có lây liên building ở floor mode (baseline local-only). |
| D7 | **Sau khi tạo run thành công: tự điền Simulation ID + tự "Tải run"** (tái dùng `onRunCreated` → `handleLoad`). | Người dùng thấy floor mode ngay, hết cảnh "Run này ở chế độ building". |
| D8 | `request_id` sinh client-side bằng `crypto.randomUUID()` mỗi lần submit; **không retry tự động** khi 400/409 (hiện lỗi cho user xử lý). | Idempotency chỉ dùng khi replay chủ ý; lỗi validation phải người dùng sửa. |
| D9 | **Không sửa backend, không migration, không đổi OpenAPI** trong task này. | API đã xong + đã test ở P3-02C/E; task này thuần frontend. |
| D10 | Kịch bản demo: dùng 2 building đã có floor data trong Neon (đã import + verify ngày 24/12: `5e372bf2-…` 12+8=20, `00dc8ba2-…` 9+5=14). | Có sẵn dữ liệu thật trong DB để test UI. |

## 3. Phạm vi

### In scope
- Service layer mới gọi `GET /api/v1/buildings/{id}/floors` + `POST /api/v1/simulations/initialize-floor` (kèm unit test).
- UI form floor mode: chọn building → xem tầng + nhập seed → submit → auto-load run.
- Mapping lỗi backend → thông báo tiếng Việt có thể hành động được.
- Test unit (helper), lint/build/test pass, browser acceptance có bằng chứng.

### Out of scope
- Sửa backend/OpenAPI/migration (D9).
- UI import dữ liệu tầng (`/floors/import`) hoặc verify snapshot — cần task riêng nếu muốn.
- Inter-floor coupling, sửa công thức SIR, suy population từ geometry.
- Chạy floor mode cho building không có floor data (backend vốn đã từ chối).

## 4. Kế hoạch triển khai

### A — Service layer (`frontend/src/services/floor-run.ts`, mới)
- [ ] Định nghĩa type khớp OpenAPI: `BuildingFloorsResponse` (coverage, floors + snapshot mới nhất), `InitializeFloorRequest/Response`.
- [ ] `fetchBuildingFloors(buildingId, signal)` → GET `/api/v1/buildings/{id}/floors`; xử lý 404/400.
- [ ] `initializeFloorRun(payload, signal)` → POST `/api/v1/simulations/initialize-floor`; trả `simulation_id`; parse lỗi backend thành error có `reason_code`.
- [ ] Helper thuần `validateFloorSeedInputs(...)` (seed ≥ 0, I+R ≤ N_f, mọi floor có seed, không trùng building/floor) — tách để unit test không cần DOM.
- [ ] Unit test `floor-run.test.ts` theo pattern `*.test.ts` hiện có (node test): validate pass/fail từng case, build payload đúng shape, mapping lỗi.

### B — UI form (`SpatialSimulationLaunch.tsx` + component con mới)
- [ ] Thêm mode selector Building/Floor; building mode không đổi hành vi (regression).
- [ ] Floor mode: với building đang chọn, tải floors; hiển thị mỗi tầng: label + floor_number + population (read-only, ghi nguồn snapshot version/status).
- [ ] Ô seed I (bắt buộc) + R (tuỳ chọn) từng tầng; building population = tổng tầng (read-only).
- [ ] Trạng thái building không đủ điều kiện: badge + lý do (missing/unverified/mismatch) và không đưa vào payload.
- [ ] Ẩn/vô hiệu `radius_m` ở floor mode (D6); giữ beta/gamma/dt/steps dùng chung.
- [ ] Client-side validate trước submit (D3, D8); nút submit disabled khi chưa hợp lệ.
- [ ] Submit thành công → `onRunCreated(simulation_id)` → controls tự load run (D7); hiện "Run đã tạo: …" như building mode.

### C — Lỗi và trạng thái
- [ ] Map `reason_code` backend → thông báo tiếng Việt: `missing_floor_data`, `unverified_floor_data`, `rejected_floor_data`, `floor_population_mismatch`, lỗi shape/seed → message cụ thể kèm building/floor.
- [ ] Loading state khi tải floors và khi initialize; empty state khi không chọn building nào.
- [ ] Không tự retry, không tự sửa input; lỗi hiển thị nguyên văn `detail` khi không map được.

### D — Kiểm thử và nghiệm thu
- [ ] `npm run lint` 0 errors; `npm test` pass (test cũ không hồi quy); `npm run build` pass.
- [ ] Backend untouched: `git diff backend/` trống (trừ những gì đã có sẵn trong working tree từ trước).
- [ ] Browser acceptance (Browser MCP, dev server local): tạo run floor qua UI bằng 2 building demo D10 → panel chuyển "floor mode" → đổi time step thấy N/S/I/R + màu tầng cập nhật → Floors panel pick building/floor đúng → chụp bằng chứng.
- [ ] Regression browser: tạo run building qua UI vẫn hoạt động y như trước.
- [ ] Ghi evidence vào `ANSWERS.md` mục P3-02H; chỉ tick checklist khi có bằng chứng tương ứng.

**Deliverable:** UI tạo floor-mode run end-to-end, tự load run sau tạo, có unit test + browser evidence.

## 5. Tiêu chí nghiệm thu

- [ ] Người dùng tạo được run floor-mode hoàn toàn trên UI (không cần dán UUID tay, không cần curl).
- [ ] Sau tạo, FloorExplorerPanel hiển thị floor mode + floor results theo time step.
- [ ] Population floor trên UI đúng bằng verified snapshot, không cho sửa, không tự suy.
- [ ] Mọi seed invalid bị chặn client-side và backend vẫn là nguồn sự thật cuối (test 400 path).
- [ ] Luồng building mode cũ không đổi (regression test + browser check).
- [ ] Không thay đổi backend/OpenAPI/migration.

## 6. Rủi ro và biện pháp

| Rủi ro | Biện pháp |
|---|---|
| Backend trả 400 vì trạng thái DB đổi sau khi UI đã load floors | Gửi nguyên lỗi `reason_code` + cho user nạp lại floors; không tự retry (D8) |
| Chọn nhiều building làm form dài | Giới hạn hiển thị gọn (collapse theo building); giữ giới hạn 500 building của backend |
| Nhầm lẫn giữa mode building/floor | Mode selector rõ ràng + nhãn "floor mode" sau khi load; building flow regression test |
| Số lẻ seed (0.5) | Validate integer/≥0 client-side; backend vẫn chặn (double protection) |

## 7. Nguyên tắc thực hiện

1. Population floor là dữ liệu có provenance — UI chỉ đọc, không sinh/sửa.
2. Không auto-rebalance, không auto-split seed.
3. Building-mode path không đổi; mọi thay đổi là additive.
4. Không tick checklist khi chưa có bằng chứng chạy thật.
5. Code trên nhánh git riêng; merge chỉ sau khi user test.

## 8. Nhánh git và quy trình (theo yêu cầu user)

- Khi bắt đầu code: tạo nhánh **`feature/p3-02h-floor-run-ui`** từ branch hiện tại, toàn bộ code P3-02H commit lên nhánh này.
- User checkout nhánh để test trên máy (dev server + Neon).
- Sau khi user xác nhận OK mới merge; nếu lỗi thì sửa tiếp trên nhánh, không đụng branch chính.
