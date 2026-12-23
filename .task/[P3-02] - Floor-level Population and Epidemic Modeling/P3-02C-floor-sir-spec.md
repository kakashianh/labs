# P3-02C — Floor-level SIR engine: specification, khởi tạo S/I/R, assumptions và kế hoạch code/test

Ngày: 2026-12-23. Trạng thái: **đã triển khai engine/API/test P3-02C** (xem `ANSWERS.md` mục báo cáo P3-02C; chưa commit/push). Tài liệu này là nguồn chính cho P3-02C; các quyết định P3-02A/P3-02B vẫn giữ nguyên.

## 1. Phạm vi và kết quả bàn giao

P3-02C triển khai một **floor-mode run** hoàn toàn tách biệt với building-level run hiện tại:

- Building-level (`simulation_mode = 'building'`): `POST /api/v1/simulations/initialize` + `POST /api/v1/simulations/{id}/run` hiện tại **không đổi hành vi, không đổi contract**.
- Floor-level (`simulation_mode = 'floor'`): thêm endpoint khởi tạo `POST /api/v1/simulations/initialize-floor`, sau đó dùng chung `POST /api/v1/simulations/{id}/run`; handler rẽ nhánh theo `simulation_mode`.
- Engine floor-level mới: các floor chạy SIR độc lập (local-only, không coupling), sau mỗi bước tổng hợp lên building và ghi cả kết quả floor lẫn aggregate building.
- Không thêm API đọc kết quả floor trong P3-02C (để P3-02E); dữ liệu được kiểm chứng qua DB trong integration test.
- Không thêm migration mới dự kiến: dùng các bảng/cột đã có từ P3-02B (`simulation_runs.simulation_mode`, `simulation_floor_states`, `simulation_floor_results`, `simulation_building_states`, `simulation_building_results`, `simulation_floor_states` composite FK bảo đảm snapshot cùng floor + đúng population).

**Deliverable:** floor SIR engine thuần (pure module), endpoint `initialize-floor`, `/run` rẽ nhánh floor, aggregate building, test unit/integration và tài liệu assumptions.

## 2. Quyết định thiết kế đã chốt (D1–D12)

| Mã | Quyết định |
|---|---|
| D1 | **Mode selection bằng `simulation_runs.simulation_mode`**, không trộn mode trong một run. `initialize` hiện tại luôn tạo run `building` (DB default). Chỉ `initialize-floor` tạo run `floor`. |
| D2 | **Floor mode strict all-or-nothing:** mọi building trong request phải hợp lệ; một building lỗi → từ chối toàn bộ request, không tạo run một phần, **không dùng `simulation_building_exclusions`**, không fallback sang building-level. |
| D3 | **Không tự chia seed:** mỗi floor phải được khai báo đủ và có `initial_infected` tường minh; `initial_recovered` tùy chọn mặc định `0.0`; `initial_s` suy ra theo công thức, không nhận từ client. Thiếu seed của bất kỳ floor nào → 400. |
| D4 | **Population floor lấy từ snapshot đã verify**, không lấy từ request; `initial_s = population_snapshot - initial_infected - initial_recovered`. Population snapshot được copy vào `simulation_floor_states.population` + `population_snapshot_id`; đổi snapshot sau đó không ảnh hưởng run đã tạo. |
| D5 | **Building population vẫn là input thủ công theo run** (số nguyên dương, khớp tuyệt đối tổng floor snapshot), được ghi vào `simulation_building_states`. |
| D6 | **Baseline P3-02C là local-only:** không lây giữa các floor và không lây giữa các building trong floor mode. Không dựng đồ thị láng giềng, không dùng KAN-23 pressure, không dùng `radius_m` để tạo edge. |
| D7 | **Cùng endpoint `/run`**, request/response schema hiện tại giữ nguyên. Với floor mode: `beta`, `gamma`, `dt`, `steps` dùng như building-level; `radius_m` vẫn được validate dải hợp lệ như building-level nhưng **không có tác dụng** (ghi rõ trong docs/OpenAPI); `excluded_invalid_geometry_count = 0`. |
| D8 | **Công thức SIR mỗi floor giống local SIR hiện tại** (explicit Euler, snapshot đầu bước, clamp flow, cùng tolerance `1e-9 + 1e-9*N`). Floor có `N_f = 0` đứng yên `S=I=R=0` mọi bước, không chia cho 0. |
| D9 | **Aggregate building sau mỗi bước:** `S_b = Σ S_f`, `I_b = Σ I_f`, `R_b = Σ R_f`; `N_b = Σ N_f` = building population đã nhập. Ghi aggregate vào `simulation_building_results` cùng `time_step`/`time` để API results/aggregate/risk/hotspots hiện tại chạy nguyên. |
| D10 | **Giới hạn tài nguyên floor mode:** tối đa `MAX_BUILDINGS = 500` building, `MAX_FLOORS = 1_000` floor/run; tổng rows dự kiến `(floors + buildings) * (steps + 1) <= 250_000`; `steps` 1..100_000; `dt * steps <= 10_000`. Validate trước khi mô phỏng/ghi DB. |
| D11 | **Ghi DB atomic + idempotent replay** giống building-level: khóa run khi persist; cùng config → 200 và trả counts hiện có; config khác → 409; một transaction chứa floor results + building aggregate results + cập nhật run completed. |
| D12 | **Không mở rộng response `/run`**: `building_count` = số building, `point_count` = số điểm aggregate building đã lưu, `time_step_count` = `steps + 1`; floor counts kiểm qua DB/API P3-02E. `GET /api/v1/simulations/{id}` đã có `simulation_mode` từ P3-02B. |

## 3. Mode selection và luồng API

### 3.1. Bảng chọn mode

| API | Mode | Hành vi |
|---|---|---|
| `POST /api/v1/simulations/initialize` | `building` | Giữ nguyên code/validation/exclusions/idempotency hiện tại. |
| `POST /api/v1/simulations/initialize-floor` (mới) | `floor` | Validate strict, tạo `simulation_runs.simulation_mode='floor'`, ghi states floor + building aggregate. |
| `POST /api/v1/simulations/{id}/run` | theo `simulation_mode` của run | `building`: chạy KAN-23 building-level hiện tại. `floor`: chạy local floor SIR + aggregate building; không query adjacency. |
| `GET /api/v1/simulations/{id}` | mọi mode | Trả `simulation_mode` (đã có), counts aggregate building. |
| Results/aggregate/risk/hotspots hiện tại | mọi mode | Đọc bảng building aggregate; floor-mode run trả aggregate building, không thay đổi contract. |

- Không có field `mode` trong request `/run` hay `/initialize`. Client chọn mode bằng endpoint initialize.
- `request_id` là unique toàn cục trên `simulation_runs`; dùng lại `request_id` của run khác mode/payload → 409 như hiện tại.
- `initialize-floor` không ghi `simulation_building_exclusions`; danh sách `excluded` không có trong response.

### 3.2. `POST /api/v1/simulations/initialize-floor`

Request:

```json
{
  "request_id": "5c1f0c5e-7d5a-4a0a-9d63-3e1f9cbb0a01",
  "buildings": [
    {
      "building_id": "5e372bf2-7abd-4ecc-b830-e64101a69f3f",
      "population": 20,
      "floors": [
        { "floor_id": "11111111-1111-4111-8111-111111111111", "initial_infected": 1.0 },
        { "floor_id": "22222222-2222-4222-8222-222222222222", "initial_infected": 0.0, "initial_recovered": 0.0 }
      ]
    }
  ]
}
```

Quy tắc field:

- `request_id`: UUID bắt buộc; idempotency key như building-level.
- `buildings`: mảng 1..500 item, `building_id` không trùng, tồn tại trong `buildings`.
- `population` mỗi building: **bắt buộc**, hữu hạn, > 0, là số nguyên (không chấp nhận số lẻ như 20.5), và **bằng đúng** tổng population snapshot của tất cả floor (dùng lại logic khớp exact của P3-02B).
- `floors`: mảng không rỗng; phải khai báo **đúng tập floor hiện có** của building trong bảng `floors` (không thiếu floor, không thừa floor, không floor của building khác, không trùng `floor_id`). Tổng `floor_id` toàn request ≤ 1_000.
- `initial_infected`: bắt buộc trên từng floor, hữu hạn, `>= 0`; không có giá trị mặc định và không lấy từ building.
- `initial_recovered`: tùy chọn trên từng floor, mặc định `0.0`, hữu hạn, `>= 0`.
- `initial_s`: **không có trong request**; luôn tính `N_f - initial_i - initial_r`. Yêu cầu `initial_i + initial_r <= N_f` (và hữu hạn) để `initial_s >= 0`; vi phạm → 400.
- Không tự sinh floor hay population; không nhận `population`/`initial_i`/`initial_r` cấp building thay cho floor. Field lạ ngoài schema (ví dụ `initial_s` ở floor hoặc seed cấp building) bị từ chối 400 (`deny_unknown_fields`).

Response `201 Created` (lần đầu) hoặc `200 OK` (idempotent replay cùng `request_payload`):

```json
{
  "simulation_id": "uuid",
  "status": "initialized",
  "simulation_mode": "floor",
  "population_source": "manual",
  "idempotent_replay": false,
  "buildings": [
    {
      "building_id": "uuid",
      "population": 20.0,
      "initial_s": 19.0,
      "initial_i": 1.0,
      "initial_r": 0.0,
      "floors": [
        {
          "floor_id": "uuid",
          "floor_number": 0.0,
          "kind": "ground",
          "label": "Ground",
          "population": 12,
          "population_snapshot_id": "uuid",
          "population_version": 1,
          "initial_s": 11.0,
          "initial_i": 1.0,
          "initial_r": 0.0
        }
      ]
    }
  ]
}
```

- `buildings` sort theo `building_id` tăng dần; `floors` sort theo `floor_number` tăng dần, rồi `floor_id`.
- Replay: so sánh `request_payload` đã chuẩn hóa (cùng convention building-level); cùng payload → 200 + dữ liệu đã lưu; khác payload → 409 `request_id was already used with a different payload`; transaction rollback để không tạo run dở dang khi lỗi.

### 3.3. Validation và mã lỗi `initialize-floor`

Thứ tự: JSON/field shape → giới hạn đếm → dữ liệu DB (building/floor/snapshot) → readiness/sum → seed per floor → ghi DB trong một transaction. Mọi lỗi validation trả `400` dạng `{"error": "..."}` (không tạo row); xung đột `request_id` trả `409`; lỗi DB/hệ thống trả `500` ẩn chi tiết.

| Trường hợp | Kết quả | Ghi chú |
|---|---|---|
| JSON sai / thiếu field bắt buộc / sai kiểu | 400 | `invalid JSON request body` / lỗi field |
| `buildings` rỗng, trùng `building_id`, quá 500 | 400 | |
| Tổng floor > 1_000 | 400 | D10 |
| `building_id` không tồn tại | 400 | Giữ convention hiện tại của `initialize` (không dùng 404 để tránh partial) |
| Building không có floor nào | 400 | `missing_floor_data` |
| Request thiếu floor của building / thừa floor / floor thuộc building khác / trùng `floor_id` | 400 | Không tự bỏ qua |
| Có floor chưa có snapshot | 400 | `incomplete_floor_data` |
| Latest snapshot bị `rejected` | 400 | `rejected_floor_data` |
| Latest snapshot còn `unverified` | 400 | `unverified_floor_data` |
| Snapshot cũ `verified` nhưng version mới hơn `unverified`/`rejected` | 400 | Chỉ chấp nhận latest snapshot verified (đúng P3-02B) |
| `population` building thiếu/≤0/không nguyên/không khớp tổng snapshot | 400 | `floor_population_mismatch` khi lệch |
| Thiếu `initial_infected` ở bất kỳ floor nào | 400 | Không auto-split/không mặc định |
| `initial_infected`/`initial_recovered` âm, không hữu hạn, hoặc tổng > population floor | 400 | |
| `request_id` đã dùng, payload khác | 409 | Idempotent cùng payload → 200 |

Các lỗi readiness dùng lại reason code của P3-02B (`missing_floor_data`, `incomplete_floor_data`, `rejected_floor_data`, `unverified_floor_data`, `floor_population_mismatch`) và đưa vào thông báo lỗi; không thêm `reason_code` vào DB.

### 3.4. Dữ liệu ghi khi initialize-floor thành công

Trong một transaction:

1. `simulation_runs`: `request_id`, `request_payload` (JSON request chuẩn hóa), `simulation_mode = 'floor'`, `status = 'initialized'`, `population_source = 'manual'` (CHECK hiện tại `'manual'`).
2. `simulation_floor_states`: mỗi floor một row `(simulation_id, floor_id, population_snapshot_id, population, initial_s, initial_i, initial_r)`:
   - `population` = snapshot.population (INTEGER, copy);
   - `population_snapshot_id` = ID của latest verified snapshot tại thời điểm initialize;
   - `initial_i` / `initial_r` từ request; `initial_s = population - initial_i - initial_r`;
   - composite FK `(floor_id, population_snapshot_id, population)` bảo đảm đúng floor + đúng population.
3. `simulation_building_states`: mỗi building một row:
   - `population` = building population đã validate (= tổng floor population);
   - `initial_s = Σ floor initial_s`, `initial_i = Σ floor initial_i`, `initial_r = Σ floor initial_r`.
4. Không ghi `simulation_building_exclusions`.

## 4. Floor SIR engine (thuần, local-only)

### 4.1. Công thức mỗi floor

Với mỗi floor `f`, `N_f > 0`, tại bước `t` dùng state đầu bước `(S_f, I_f, R_f)`:

```
infection_pressure_f = beta * (I_f / N_f)          # không có neighbor term
raw_infection_f      = infection_pressure_f * S_f * dt
raw_recovery_f       = gamma * I_f * dt
infection_f          = min(raw_infection_f, S_f)   # clamp flow
recovery_f           = min(raw_recovery_f, I_f)

S_f' = S_f - infection_f
I_f' = I_f + infection_f - recovery_f
R_f' = R_f + recovery_f
```

- Mọi floor trong cùng bước dùng snapshot đầu bước; chỉ swap sang state mới sau khi **tất cả** floor/building của bước đó validate xong (synchronous, không cascade trong cùng bước).
- `N_f = 0`: state ban đầu phải đúng `S_f = I_f = R_f = 0` (lệch → `PopulationMismatch`) và giữ nguyên `0,0,0` mọi bước; bỏ qua phép chia, không tạo NaN.
- Validation từng bước: `S,I,R` hữu hạn, `>= 0` (clamp roundoff trong tolerance), `|S+I+R - N_f| <= 1e-9 + 1e-9*N_f`; nếu vi phạm/overflow → `NumericalInstability`.
- `beta >= 0`, `gamma >= 0`, hữu hạn; `dt > 0` hữu hạn; `steps` 1..100_000; `dt * steps <= 10_000` (giống `sir.rs`/`spatial_sir.rs`).
- `time = time_step * dt`, ghi cả `time_step = 0` (initial state) đến `steps`.

### 4.2. Aggregate building

Sau mỗi bước (kể cả bước 0), với mỗi building:

```
S_b = Σ_f S_f;  I_b = Σ_f I_f;  R_b = Σ_f R_f;  N_b = Σ_f N_f
```

- `N_b` phải bằng `simulation_building_states.population` đã lưu (tổng floor state population); nếu lệch → lỗi conflict/internal, không ghi.
- Validate aggregate finite, không âm, conservation `|S_b+I_b+R_b - N_b| <= 1e-9 + 1e-9*N_b` trước khi ghi.
- Thứ tự output ổn định: floor points sort `(time_step, building_id, floor_id)`; aggregate points sort `(time_step, building_id)` (hoặc sort theo building_id/floor_id trước khi append; kết quả phải deterministic và không phụ thuộc thứ tự input).

### 4.3. Giới hạn và resource checks (D10)

- `MAX_BUILDINGS = 500` (dùng chung khái niệm với building-level).
- `MAX_FLOORS = 1_000` tổng floor trong run.
- `MAX_RESULT_ROWS = 250_000` **tổng rows dự kiến** = `(floors + buildings) * (steps + 1)`; nếu vượt → 400 trước khi chạy/ghi.
- `MAX_STEPS = 100_000`, `MAX_SIMULATION_DURATION = 10_000.0` (dùng lại constants `sir.rs`).
- Kiểm tra tổng rows bằng phép nhân checked để tránh overflow.

## 5. Chạy floor mode qua `POST /api/v1/simulations/{id}/run`

1. Đọc `simulation_runs.simulation_mode` (404 nếu không có run). Nếu `building`: giữ nguyên đường code hiện tại (không đọc bảng floor). Nếu `floor`: đi nhánh floor.
2. Validate request như hiện tại: JSON, `beta`, `gamma`, `dt`, `steps`, `radius_m` (finite, > 0, ≤ 5000 — giữ contract; **không dùng radius** trong floor mode), duration/steps.
3. Đọc state floor-mode:
   - `simulation_building_states` của run (phải không rỗng);
   - `simulation_floor_states JOIN floors` để lấy `floor_id`, `building_id`, `population`, `initial_*`;
   - kiểm tra consistency: mọi building state có ít nhất một floor state; mọi floor state thuộc building có trong run; tổng `population` floor của từng building khớp `simulation_building_states.population`; nếu không → 409 `floor-mode run state is inconsistent` (không chạy).
4. Gọi `simulate_floor_sir(...)` thuần; nếu lỗi validation → 400; numerical → 500 ẩn chi tiết.
5. Khóa run `SELECT ... FOR UPDATE`:
   - Nếu `status = 'completed'`: so sánh `simulation_config` với request JSON; khác → 409; giống → 200 response replay với counts lấy từ `simulation_building_results` (như building-level; floor counts không có trong response).
   - Nếu `status != 'initialized'` → 409.
   - Nếu `initialized`: trong cùng transaction ghi:
     - `simulation_floor_results`: tất cả floor points `(simulation_id, floor_id, time_step, time, susceptible, infected, recovered)`; batch 500 rows như building-level;
     - `simulation_building_results`: tất cả aggregate building points cùng `time_step`/`time`;
     - `UPDATE simulation_runs SET status='completed', simulation_config=$2, completed_at=NOW()`.
   - Commit; trả `201` với `RunSpatialSirResponse` hiện tại: `building_count` = số building, `point_count` = số aggregate building points (`buildings * (steps+1)`), `time_step_count = steps + 1`, `excluded_invalid_geometry_count = 0`.
6. Idempotent replay: cùng config → 200 + counts building aggregate; khác config → 409; không ghi thêm row (PK chặn trùng).

**Lưu ý:** floor mode không gọi `build_building_adjacency` và không dùng `radius_m`; mọi test phải chứng minh kết quả không phụ thuộc `radius_m`. Building mode giữ nguyên adjacency/KAN-23 và toàn bộ test hiện tại.

## 6. Assumptions transmission (đã ghi rõ; chưa triển khai coupling)

Baseline P3-02C **chỉ có intra-floor transmission** trong từng floor:

- Mỗi floor là một quần thể đồng nhất, trộn đều (homogeneous well-mixed), kín (closed population).
- **Không** lây giữa các floor trong cùng building: không có vertical adjacency, cầu thang, thang máy, ống thông gió, luồng di chuyển; không dùng `I_f` của floor khác trong công thức của floor hiện tại.
- **Không** lây giữa các building trong floor mode: không dùng KAN-23 neighbor pressure, không dựng edge theo `radius_m`/footprint, không cộng pressure từ building khác.
- **Không** có feedback trong cùng bước: mọi floor dùng state đầu bước; aggregate building chỉ là tổng sau bước, không được đưa ngược vào floor trong cùng bước hay các bước sau.
- **Cùng tham số** `beta`, `gamma`, `dt` cho mọi floor trong run; không điều chỉnh theo `floor_area_m2`, `elevation_m`, chiều cao, số tầng, footprint, LOD3 hay loại floor (basement/ground/upper/mezzanine).
- **Không** di chuyển dân cư, không nhập ca nhiễm từ ngoài, không birth/death, không waning immunity; population mỗi floor cố định suốt run (lấy từ snapshot tại initialize).
- Floor `N_f = 0` inert (`S=I=R=0`); không dùng dân số 0 để suy diễn.
- Kết quả floor chỉ là mô phỏng SIR nội bộ từng floor, **không phải** mô hình tiếp xúc thực tế giữa các tầng; building aggregate là tổng các đường cong độc lập nên không được diễn giải là lây lan qua lại giữa tầng.
- **P3-02D mới được bàn coupling liên tầng/liên building cho floor mode**, với spec riêng, tham số và validation riêng; P3-02C không thêm tham số coupling, không đọc dữ liệu adjacency, không thay đổi `simulate_floor_sir` để nhận pressure ngoài. Mọi đề xuất coupling phải được review/approval trước khi code.

## 7. Invariants và tiêu chí nghiệm thu P3-02C

- **I1 (floor conservation):** từng floor, mọi `time_step ∈ [0, steps]`: `S,I,R` hữu hạn, `>= 0`, `|S+I+R - N_f| <= 1e-9 + 1e-9*N_f`.
- **I2 (aggregate):** với mỗi bước, aggregate building đã ghi = tổng floor state tại bước đó; conservation với `N_b = Σ N_f`; không âm, hữu hạn.
- **I3 (synchronous/deterministic):** bước `t` chỉ dùng state bước `t-1`; cùng input/config cho cùng kết quả, không phụ thuộc thứ tự input; `time = time_step * dt`.
- **I4 (isolation):** floor không seed `I=0` mãi `I=R=0`; seed ở một floor không làm floor/building khác đổi so với chạy riêng; `radius_m` khác nhau cho cùng kết quả floor mode.
- **I5 (mode separation):** run `building` không ghi bảng floor; run `floor` không ghi `simulation_building_exclusions`; `initialize` cũ không đổi kết quả so với trước P3-02C; building không có floor vẫn chạy building-level.
- **I6 (atomic/idempotent):** mọi lỗi initialize/run rollback sạch; replay cùng payload/config trả 200 không nhân đôi row; payload/config khác 409.

## 8. Kế hoạch code (đã thực hiện — xem `ANSWERS.md`)

| Bước | File/module dự kiến | Nội dung |
|---|---|---|
| 1 | `backend/src/simulation/floor_sir.rs` (mới) | Pure engine: `FloorSirState/Config/Point`, `BuildingAggregatePoint`, `FloorSirResult`, `FloorSirError`; `simulate_floor_sir`, validate, special-case `N=0`, aggregate, sort deterministic, limits D10; unit tests. |
| 2 | `backend/src/simulation/mod.rs` | `pub mod floor_sir;`. |
| 3 | `backend/src/routes/floor_simulation_init.rs` (mới) | `POST /api/v1/simulations/initialize-floor`: request/response DTO, validate shape/limits/seeds, query building/floors/latest verified snapshot, tái dùng readiness P3-02B, strict all-or-nothing transaction, idempotent replay, ghi states floor + building aggregate; unit test validation helper. |
| 4 | `backend/src/routes/mod.rs`, `backend/src/router.rs` | Đăng ký module/router mới; không đổi `initialize` hiện tại. |
| 5 | `backend/src/routes/spatial_simulation_run.rs` | Rẽ nhánh theo `simulation_mode`; giữ nguyên nhánh building; nhánh floor đọc states, consistency check, gọi engine, ghi floor results + aggregate building results + complete trong một transaction; replay counts; `radius_m` validate nhưng không dùng; không gọi adjacency cho floor. |
| 6 | `backend/src/simulation/floor.rs` (tái dùng) | Dùng `evaluate_floor_readiness`, `building_population_matches_floor_total`, hằng reason; không sửa semantics P3-02B trừ khi test cho thấy cần. |
| 7 | `backend/openapi/openapi.json`, `backend/src/routes/openapi.rs` | Thêm path/schema `initialize-floor`; mô tả `/run` rẽ nhánh + `radius_m` không dùng ở floor mode; ErrorResponse refs; test OpenAPI. Không đổi schema `/run` hiện tại. |
| 8 | Tests + CI | Thêm `backend/tests/floor_simulation_api.rs`; cập nhật `.github/workflows/ci.yml` danh sách testcontainers; giữ nguyên các test hiện có. |
| 9 | Docs/plan/ANSWERS | Ghi assumptions + kết quả thực tế vào spec/ANSWERS; tick plan P3-02C khi có bằng chứng test. Không thêm migration mới trừ khi phát hiện thiếu constraint. |

## 9. Kế hoạch test

### 9.1. Unit test thuần (`simulation/floor_sir.rs`, route validation)

1. Trả đủ `steps+1` điểm, gồm bước 0; đúng `time_step`/`time`; sort deterministic; input đảo thứ tự cho cùng kết quả.
2. Một floor, một bước khớp công thức local SIR (`beta*S*I/N*dt`, `gamma*I*dt`), không có neighbor term; so sánh với `sir::simulate` local (cùng công thức) cho cùng điều kiện.
3. Hai floor cùng building: seed floor A, floor B không seed → B giữ `I=R=0`, A tiến triển; đổi seed sang B phản ánh đối xứng; không có tương tác.
4. Hai building: seed building A, floor building B không đổi; floor không phụ thuộc `radius_m` (engine không nhận radius).
5. Conservation + non-negative + finite cho từng floor và aggregate ở mọi bước (nhiều cấu hình beta/gamma/dt); floor `N=0` đứng yên `0,0,0` mọi bước.
6. Boundaries: không seed → không sinh nhiễm; `beta=0` chỉ recovery; `gamma=0` không recovery; `S=0`; `I=0`; `R=N`; roundoff clamp; hai bước liên tiếp đúng công thức snapshot đầu bước.
7. Validate lỗi: danh sách floor rỗng/quá `MAX_FLOORS`; trùng `floor_id`; population âm/non-finite (0 hợp lệ); state âm/non-finite; conservation mismatch; beta/gamma/dt/steps/duration sai; vượt `MAX_RESULT_ROWS` do tổng floor + building rows; overflow → `NumericalInstability`.
8. Aggregate: `S_b/I_b/R_b = Σ` từng bước; `N_b = Σ N_f`; aggregate của floor có N=0 vẫn đúng.
9. Validation initialize (helper thuần hoặc tách được): `initial_s = N - I - R`; `initial_recovered` mặc định 0; reject I+R>N, seed âm/NaN/∞, thiếu `initial_infected`; reject population building lẻ/0/âm; reject floor thiếu/thừa/trùng/khác building; reject `buildings` rỗng/trùng/quá 500.

### 9.2. Integration test (`backend/tests/floor_simulation_api.rs`, Testcontainers PostGIS 17-3.5)

Setup dùng các API P3-02B (import/tạo floor, verify, validate) hoặc SQL tương đương; chạy migrations thật (gồm 2 migration P3-02B). Dùng `FLOOR_TEST_DATABASE_URL` fallback như `floor_api.rs` để chạy local ngoài Docker-in-Docker.

1. **Happy path initialize-floor:** 2 building, một building 2 floor verified (ví dụ minh họa N=20: 12+8), building kia 1 floor; seed tường minh từng floor → 201; response `simulation_mode='floor'`, `population_source='manual'`, `idempotent_replay=false`, buildings/floors đúng thứ tự, `initial_s/i/r` đúng; DB: 1 `simulation_runs` mode floor, đủ `simulation_floor_states` trỏ đúng snapshot ID + population copy, đủ `simulation_building_states` bằng tổng floor, 0 exclusions; `GET /api/v1/simulations/{id}` trả `simulation_mode='floor'`.
2. **Idempotent initialize:** gửi lại cùng payload → 200, cùng `simulation_id`, không thêm row; cùng `request_id` payload khác → 409, không thêm row.
3. **Reject strict (mỗi case 400 + không có run/state row mới):** building không tồn tại; building không có floor; thiếu khai báo 1 floor; khai báo thừa floor; floor của building khác; trùng floor; snapshot chưa verify; latest snapshot rejected; snapshot missing; building population lệch tổng floor (21, 20.5); thiếu `initial_infected` một floor; seed âm/NaN/∞; `initial_i + initial_r > floor population`; tổng floor > 1_000; buildings rỗng/trùng/quá 500; building-level `population`/`initial_infected` không được dùng thay seed floor.
4. **Happy path run floor:** initialize 1 building 2 floor (một floor seed, một floor zero), chọn config nhỏ (beta/gamma/dt/steps) → 201; DB floor results = `F*(steps+1)`, building aggregate = `B*(steps+1)`; bước 0 bằng states; mỗi bước aggregate = tổng floor trong tolerance; conservation từng floor + building; floor không seed giữ `I=R=0`; seeded floor infected thay đổi đúng công thức/khác 0; run status `completed`, `simulation_config` lưu đúng, summary counts đúng; floor rows không có cho bước thiếu.
5. **Không coupling:** chạy cùng config với `radius_m=1` và `radius_m=5000` (không đổi seed/floor) → floor results giống nhau hoàn toàn; building aggregate giống nhau; `excluded_invalid_geometry_count=0`; building không seed không bị lây.
6. **Idempotent run:** replay cùng config → 200, cùng counts, không nhân đôi row; khác config → 409, dữ liệu giữ nguyên.
7. **Consistency check run:** giả lập DB state floor-mode lệch (xóa/không có floor state cho building hoặc sửa tổng population—nếu constraint cho phép test setup riêng) → 409, không ghi results; ít nhất test nhánh không có `simulation_floor_states` cho run floor (tạo run floor thủ công) → 409/400 rõ ràng, không ghi row.
8. **Regression building-level:** building không có floor data vẫn `initialize` + `run` building-level như cũ; summary `simulation_mode='building'`; không có row bảng floor; kết quả building-level giữ nguyên theo test hiện có (`spatial_sir_initialization_api`, `spatial_sir_results_api`, `spatial_risk_api`, `spatial_hotspots_api`).
9. **Existing aggregate API trên run floor:** sau run floor, `GET /api/v1/simulations/{id}/results` / `aggregate` (và nếu có thể risk/hotspots) trả dữ liệu aggregate building đúng như DB, không lỗi; chứng minh backward compatibility của D9.
10. **Limits:** steps/rows vượt `MAX_RESULT_ROWS` hoặc floors > `MAX_FLOORS` → 400 trước khi ghi; `steps=100_000` + dt vượt duration → 400.

### 9.3. Lệnh kiểm tra dự kiến

- `cargo fmt --all -- --check`
- `cargo clippy --all-targets --all-features -- -D warnings`
- `cargo test --lib` (unit floor_sir, floor, OpenAPI)
- `cargo test --test floor_simulation_api --test floor_api --test spatial_sir_initialization_api --test spatial_sir_results_api --test spatial_risk_api --test spatial_hotspots_api -- --nocapture` (Testcontainers/PostGIS; local fallback `FLOOR_TEST_DATABASE_URL` cho các test floor)
- Cập nhật `.github/workflows/ci.yml` thêm `--test floor_simulation_api`.

## 10. Rủi ro và cách xử lý

| Rủi ro | Cách xử lý trong kế hoạch |
|---|---|
| Vô tình dùng KAN-23/adjacency cho floor mode | Nhánh floor không gọi `build_building_adjacency`; test `radius_m` bất biến; code review nhánh `simulation_mode`. |
| Chia seed sai/ngầm định | `initial_infected` bắt buộc per floor; test reject thiếu seed; không có field seed cấp building trong schema `initialize-floor`. |
| Aggregate lệch floor do thứ tự/làm tròn | Tính aggregate từ cùng state snapshot sau mỗi bước; test conservation + so sánh DB aggregate với tổng floor; tolerance `1e-9 + 1e-9*N`. |
| Floor `N=0` gây NaN | Nhánh đặc biệt `N=0` inert; test riêng. |
| Ghi dở dang khi replay/lỗi | Một transaction; khóa run `FOR UPDATE`; replay so sánh config; test rollback/idempotency. |
| Vượt giới hạn rows khi có nhiều floor | Validate `(floors+buildings)*(steps+1) <= 250_000` trước khi chạy; test limit. |
| Ảnh hưởng building-level | Không sửa `initialize`; nhánh run building giữ nguyên; chạy lại test regression hiện có. |

## 11. Checklist nghiệm thu P3-02C (dùng khi triển khai xong)

- [ ] Spec + assumptions inter-floor được ghi rõ (tài liệu này).
- [ ] `floor_sir.rs` pure engine + unit tests pass.
- [ ] `POST /api/v1/simulations/initialize-floor` strict validation + states + idempotency pass.
- [ ] `/run` rẽ nhánh floor: ghi floor results + aggregate building, idempotent, consistency check.
- [ ] Invariants I1–I6 có test chứng minh; building-level path regression pass.
- [ ] OpenAPI + test OpenAPI cập nhật; CI thêm `floor_simulation_api`; plan tick khi có bằng chứng.
