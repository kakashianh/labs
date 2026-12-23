# P3-02D — Inter-floor / inter-building transmission: decision record và specification

Ngày: 2026-12-23. Trạng thái: **decision record/spec đã viết; đề xuất đang chờ review/approval; chưa triển khai coupling**. Tài liệu này là nguồn chính cho P3-02D; các quyết định P3-02A/P3-02B/P3-02C vẫn giữ nguyên. P3-02C baseline local-only đã triển khai (`a436c18`) và **không bị thay đổi** bởi tài liệu này.

## 1. Mục tiêu, phạm vi và trạng thái quyết định

P3-02D xử lý câu hỏi: có nên thêm truyền nhiễm giữa các tầng (inter-floor) hoặc giữa các building ở cấp floor (inter-building floor coupling) vào floor-mode simulation hay không, và nếu có thì định nghĩa node/edge/adjacency/distance/weight, tham số và validation như thế nào.

Trạng thái hiện tại:

- **Baseline đang chạy:** floor-mode của P3-02C chỉ có intra-floor SIR local-only; không có cạnh giữa các floor/building, không dùng `radius_m`, không gọi adjacency building-level, building aggregate chỉ là tổng floor state sau mỗi bước.
- **P3-02D hiện chỉ là decision record/spec:** không thêm migration, engine, API, cấu hình hay UI nào trước khi assumptions/parameters/validation được review/approval.
- **Đề xuất chính:** giữ baseline local-only làm mặc định và bắt buộc cho đến khi có dữ liệu/approval; ghi lại một phương án coupling giả định (Option B: cùng building, giữa các floor kề nhau theo level) để review sau, kèm điều kiện rõ ràng. Phương án này **chưa được duyệt**.

**Deliverable của P3-02D:** transmission model decision record (tài liệu này) và implementation **chỉ khi** assumptions, parameters, validation strategy được review/approval. Nếu không có approval hoặc thiếu dữ liệu, giữ baseline P3-02C và ghi rõ giới hạn.

## 2. Quyết định của decision record (D1–D9)

| Mã | Quyết định / đề xuất | Trạng thái |
|---|---|---|
| D1 | **Không triển khai coupling chưa được duyệt.** P3-02D không sửa `floor_sir.rs`, `/run`, `/initialize-floor`, DB schema hay OpenAPI để bật coupling cho đến khi có approval riêng. | Đã chốt (quy trình) |
| D2 | **Baseline local-only vẫn là mặc định và fallback.** Mọi floor trong floor mode tiếp tục chạy SIR intra-floor độc lập như P3-02C; building aggregate vẫn là tổng floor states, không feedback. | Đã chốt (kế thừa P3-02C D6/D9) |
| D3 | **Không mặc định lây giữa hai tầng chỉ vì cùng building** và cũng không tuyên bố ngoài phạm vi rằng thực tế không có lây; đây là baseline đơn giản có ghi assumptions. | Đã chốt (plan P3-02) |
| D4 | **Đề xuất Option B (chưa duyệt): vertical coupling trong cùng building.** Node truyền nhiễm chỉ là floor; cạnh vô hướng giữa các floor kề nhau theo `floor_number` trong cùng building; khoảng cách là chênh lệch level (không phải mét); trọng số `1/d_levels`; neighbor prevalence chuẩn hóa theo tổng trọng số; hệ số `alpha_v` mặc định 0 (tắt). | **Đề xuất, chờ approval** |
| D5 | **Không đề xuất inter-building floor coupling hay mixed building/floor run trong P3-02D.** Muốn thêm phải có spec/approval riêng; không tái sử dụng KAN-23 building-level cho floor mà chưa định nghĩa lại distance/weight và chống double-counting. | Đã chốt (phạm vi proposal) |
| D6 | **Định nghĩa chống double-counting** theo mục 6: một loại node floor, building chỉ là aggregate; mỗi cặp floor một cạnh duy nhất; không dùng đồng thời building-level pressure và floor-level pressure; synchronous start-of-step; aggregate không đưa ngược vào floor. | Đã chốt (thiết kế bắt buộc nếu Option B được duyệt) |
| D7 | **Tham số và validation (đề xuất):** `vertical_coupling_alpha >= 0` hữu hạn, mặc định `0.0`; `vertical_radius_levels > 0` hữu hạn, mặc định `1.0`, tối đa `10.0`; `beta/gamma/dt/steps` giữ nguyên như building/floor mode; `radius_m` vẫn validate dải hợp lệ nhưng không dùng nếu không có inter-building floor coupling. | **Đề xuất, chờ approval** |
| D8 | **Schema/migration:** Option B không cần bảng/cột mới vì adjacency suy ra từ `floors.floor_number` trong cùng building; tham số (nếu duyệt) lưu trong `simulation_runs.simulation_config` JSON. Chỉ tạo migration mới nếu sau này cần dữ liệu vật lý như stairs/elevator/contact graph riêng. | **Đề xuất, chờ approval** |
| D9 | **Giới hạn diễn giải:** mọi phương án coupling chỉ là giả định tham số hóa; chưa có dữ liệu tiếp xúc/di chuyển để hiệu chỉnh, không được tuyên bố là mô phỏng tiếp xúc thực tế hay hướng dẫn y tế. | Đã chốt |

## 3. Đánh giá dữ liệu cần thiết cho inter-floor transmission

### 3.1. Dữ liệu hiện có và dữ liệu còn thiếu

| Hạng mục dữ liệu | Hiện trạng | Cần cho việc gì | Khoảng trống / tác động |
|---|---|---|---|
| Floor identity + building + `floor_number`/`kind`/`label` | Có trong `floors` (`P3-02B`); convention `0` ground, `+` upper, `-` basement, `.5` mezzanine; unique `(building_id, floor_number)` | Xác định node floor và thứ tự level trong cùng building | Đủ cho adjacency theo level giả định (Option B), chưa phải khoảng cách vật lý |
| Population snapshot floor đã verify | Có workflow `floor_population_snapshots` + verify; `simulation_floor_states` copy snapshot khi initialize | `N_f`, `I_f/N_f`, conservation từng floor | Chưa có dữ liệu floor thật trong Neon; các test chỉ import qua PostGIS container; không suy population từ geometry/area/LOD3 |
| `elevation_m`, `floor_area_m2` | Cột nullable trong `floors`; không bắt buộc có nguồn/đủ mọi floor | Có thể mô tả hình học/độ cao nếu có nguồn | Không dùng làm population; không đủ tin cậy để tính khoảng cách dọc thực tế khi nullable/khác vertical reference; P3-02D không dùng hai cột này làm mặc định |
| Stairs / thang máy / lối nối tầng (vị trí, sức chứa, lịch hoạt động) | **Chưa có** bảng/cột/nguồn dữ liệu | Xác định cạnh di chuyển thực tế giữa các tầng, trọng số tiếp xúc | Thiếu hoàn toàn; không thể hiệu chỉnh vertical adjacency theo cầu thang/thang máy |
| Luồng di chuyển / lịch sử dụng / thời gian lưu trú của người trong building | **Chưa có** | Ước lượng tần suất tiếp xúc giữa tầng, occupancy theo thời gian | Thiếu; mọi trọng số chỉ là giả định |
| Hệ thống thông gió / airflow dùng chung giữa tầng | **Chưa có** | Mô hình lây truyền qua khí dung/ống gió liên tầng | Thiếu; không đưa vào baseline/đề xuất hiện tại |
| Dữ liệu ca bệnh/ổ dịch theo tầng để hiệu chỉnh | **Chưa có** | Calibrate `beta`, `gamma`, `alpha_v`, bán kính/tầng liên quan | Thiếu; không có cơ sở chọn giá trị "đúng", chỉ chạy kịch bản giả định |
| Building footprint/footprint hiện có | Có trong `buildings` (EPSG:4326) và adjacency building-level theo footprint/KAN-23 | Chỉ cho building-level | Không mô tả vị trí tầng hay đường tiếp xúc giữa floor; không tái sử dụng trực tiếp cho floor nếu chưa định nghĩa semantics |

### 3.2. Kết luận đánh giá dữ liệu

- Không có dữ liệu vận hành/tiếp xúc/cầu thang/thang máy/thông gió hoặc dữ liệu hiệu chỉnh để mô hình hóa di chuyển giữa tầng một cách có căn cứ.
- Dữ liệu hiện có chỉ đủ cho một **giả định tham số hóa** theo cấu trúc level của floor (Option B), không đủ để khẳng định tiếp xúc thực tế.
- Vì vậy baseline local-only (P3-02C) được giữ làm mặc định; P3-02D không triển khai coupling trước approval và không tự tạo dữ liệu giả làm nguồn sự thật.

## 4. Baseline hiện tại (P3-02C local-only)

Mỗi floor `f` trong floor-mode run là một node độc lập, quần thể kín, trộn đều; state đầu bước `(S_f, I_f, R_f)`, population cố định `N_f` từ snapshot đã verify:

```text
N_f > 0:
  infection_pressure_f = beta * (I_f / N_f)       # không có neighbor term
  raw_infection_f      = infection_pressure_f * S_f * dt
  raw_recovery_f       = gamma * I_f * dt
  infection_f          = min(raw_infection_f, S_f)
  recovery_f           = min(raw_recovery_f, I_f)
  S_f' = S_f - infection_f
  I_f' = I_f + infection_f - recovery_f
  R_f' = R_f + recovery_f

N_f = 0: state phải đúng S_f = I_f = R_f = 0 và giữ nguyên mọi bước.
```

- Tất cả floor dùng snapshot đầu bước, explicit Euler đồng bộ, clamp flow, tolerance `1e-9 + 1e-9 * N`, không cascade trong cùng bước.
- Sau mỗi bước: `S_b = Σ S_f`, `I_b = Σ I_f`, `R_b = Σ R_f`; building chỉ là aggregate, không truyền nhiễm ngược lại floor.
- Floor mode hiện không dựng adjacency, không dùng `radius_m`, không dùng KAN-23 pressure; building-level path giữ nguyên adjacency footprint/KAN-23 và không bị thay đổi.
- Ưu điểm: đơn giản, deterministic, không cần dữ liệu liên tầng, giữ conservation từng floor/building, không double-counting.
- Hạn chế: không có lây giữa các tầng kể cả khi thực tế có người di chuyển giữa tầng; kết quả building aggregate chỉ là tổng các đường cong độc lập.

## 5. Các phương án và so sánh

### 5.1. Option A — Giữ baseline local-only (khuyến nghị mặc định)

Không thêm coupling. Đây là phương án duy nhất được chấp nhận triển khai ngay ở thời điểm hiện tại, vì P3-02C đã hoàn thành và không có dữ liệu để hiệu chỉnh coupling.

- Không cần thêm dữ liệu, tham số, migration hay API.
- Không thay đổi kết quả building-level hoặc floor-mode hiện có.
- Ghi rõ limitation: không mô phỏng lây liên tầng/không đại diện tiếp xúc thực tế.

### 5.2. Option B — Vertical coupling trong cùng building (đề xuất chờ duyệt, chưa triển khai)

A coupling giữa các floor trong **cùng một building** theo trật tự level; không có cạnh giữa các building. Định nghĩa chi tiết ở mục 6.

- Cần thêm tham số coupling (mục 7) và test/validation mới; không cần migration nếu chỉ suy ra cạnh từ `floors`.
- Rủi ro: trọng số là giả định, không có dữ liệu thực tế; tăng độ phức tạp và nguy cơ diễn giải quá mức nếu không ghi rõ assumption.
- Chỉ triển khai sau khi người dùng review/approval D4, D6, D7, D8.

### 5.3. Option C — Inter-building floor coupling hoặc mixed building/floor (không đề xuất trong P3-02D)

- Các phương án nối floor giữa các building (theo footprint, khoảng cách building, floor-to-floor) hoặc trộn building-level và floor-level trong cùng run làm tăng mạnh nguy cơ double-counting (vừa có pressure building vừa có pressure floor, vừa tính building node vừa tính floor node), cần map distance/weight mới, dữ liệu khoảng cách thực tế giữa các tầng khác building và validation phức tạp.
- Không có dữ liệu liên tầng/liên building ở cấp floor để hiệu chỉnh.
- Quyết định: **không đưa vào P3-02D**; nếu sau này cần, phải có spec/approval riêng, định nghĩa lại node/edge/distance/weight và chứng minh không double-count với building-level.

### 5.4. So sánh tổng hợp

| Tiêu chí | Option A: baseline local-only | Option B: vertical cùng building (đề xuất) | Option C: inter-building floor / mixed |
|---|---|---|---|
| Dữ liệu cần | Không cần thêm | Chỉ cần floor list/`floor_number` + population snapshot đã có; không có dữ liệu vật lý thực | Cần footprint/floor mapping, dữ liệu khoảng cách liên building ở cấp floor, nhiều giả định hơn |
| Độ phức tạp engine/API | Đã có, thấp | Trung bình: thêm adjacency nội bộ, trọng số, tham số, test | Cao; dễ trùng lặp với building-level KAN-23 |
| Nguy cơ double-counting | Không | Thấp nếu tuân thủ mục 6 (chỉ floor node, không building node truyền nhiễm) | Cao nếu không có spec mới |
| Ảnh hưởng kết quả hiện tại | Không | Chỉ khi bật `alpha_v > 0`; `alpha_v = 0` phải trùng baseline | Có thể làm thay đổi building-level nếu trộn mode |
| Dữ liệu hiệu chỉnh | Không có | Không có; trọng số chỉ là kịch bản giả định | Không có |
| Tương thích ngược | Tuyệt đối | Có, nếu tham số optional và mặc định tắt | Khó, cần thay đổi mode/schema |
| Khuyến nghị hiện tại | **Chấp nhận, mặc định** | **Chỉ để review/approval, chưa code** | **Không đưa vào P3-02D** |

## 6. Định nghĩa node / edge / adjacency / distance / weight / chống double-counting cho Option B

Phần này là đặc tả đề xuất để review; **chưa phải cam kết triển khai**.

### 6.1. Node

- Mỗi floor trong floor-mode run là **một node duy nhất**, khóa bởi `floor_id`, gắn `building_id`, population `N_f > 0` hoặc `N_f = 0` từ `simulation_floor_states` (snapshot đã verify lúc initialize), state `(S_f, I_f, R_f)`.
- **Building không phải node truyền nhiễm** khi bật Option B. Building chỉ là aggregate view sau mỗi bước (`S_b = Σ S_f`, ...), không có state riêng tham gia lây, không nhận thêm flow ngoài tổng floor.
- Không tạo node cho floor không có trong run, floor chưa verify, hoặc building-level state.

### 6.2. Edge và adjacency

- **Chỉ trong cùng building:** cạnh chỉ nối hai floor `f`, `g` có cùng `building_id` trong run. Không có cạnh giữa hai building khác nhau, không có cạnh building-footprint, không có cạnh ảo xuyên tầng.
- **Adjacency theo level kề nhau:** với mỗi building, sắp xếp các floor trong run theo `(floor_number ASC, floor_id ASC)` và chỉ xét các cặp kề nhau trong danh sách đó: `(f_k, f_{k+1})` (không tạo cạnh trực tiếp giữa hai floor không kề trong danh sách). Cạnh chỉ được tạo nếu `d_levels = |floor_number_{k+1} - floor_number_k|` thỏa `0 < d_levels <= vertical_radius_levels`.
  - Ví dụ: ground `0` ↔ upper `1` có `d = 1.0`; ground `0` ↔ mezzanine `0.5` có `d = 0.5`; basement `-1` ↔ ground `0` có `d = 1.0`.
  - Nếu một building thiếu floor trung gian (ví dụ chỉ có `0` và `2`), cặp kề trong danh sách có `d = 2.0`; với `vertical_radius_levels = 1.0` mặc định thì không tạo cạnh (tránh tự bắc cầu qua tầng không có dữ liệu). Có thể tăng `vertical_radius_levels` nếu approval cho phép, vẫn chỉ theo cặp kề nhau trong danh sách.
- **Cạnh vô hướng, chuẩn hóa một lần:** mỗi cặp floor chỉ có tối đa một cạnh `{f, g}` với khóa chuẩn `(min(floor_id), max(floor_id))`; không tạo hai chiều riêng, không self-edge (`f != g`), không cạnh trùng. Cạnh được dùng đối xứng cho cả hai đầu.
- **Nguồn sinh cạnh:** server tự suy ra từ `floors` trong run (không nhận danh sách edge tùy ý từ client ở phiên bản đầu); nếu engine API nội bộ nhận edge list thì phải validate đủ các điều kiện trên.
- **Số cạnh tối đa:** với mỗi building có `k` floor trong run, tối đa `k - 1` cạnh; toàn run tối đa `F - B ≤ MAX_FLOORS - 1` cạnh (với `MAX_FLOORS = 1_000`), không sinh complete graph.
- **Floor `N=0`:** floor `N_f = 0` inert `(S=I=R=0)` mọi bước, không chia 0; cạnh nối tới floor có `N_g = 0` không đóng góp prevalence và không được tính vào tổng trọng số của hàng xóm.

### 6.3. Distance semantics

- Khoảng cách cạnh là `d_levels = |floor_number_f - floor_number_g|` theo **đơn vị level của convention floor_number** (ground `0`, upper `1`, basement `-1`, mezzanine `0.5`), **không phải mét**.
- Không dùng `elevation_m`, `floor_area_m2`, chiều cao building, LOD3 hay footprint để tính khoảng cách trong Option B vì các dữ liệu này nullable/không nhất quán vertical reference và không phải nguồn đã xác minh. Nếu sau này có dữ liệu độ cao/cầu thang thực, phải có spec riêng.
- `vertical_radius_levels` là ngưỡng level tối đa cho cạnh kề (mặc định đề xuất `1.0`, hữu hạn, `> 0`, `<= 10.0`); đây không phải bán kính vật lý và không thay thế `radius_m`.

### 6.4. Weight và công thức pressure

- Với cạnh `{f, g}` hợp lệ: `w_fg = 1.0 / d_levels` (dương, hữu hạn; `d_levels > 0`). Khoảng cách level càng nhỏ thì trọng số càng lớn (ví dụ mezzanine `d=0.5` có trọng số `2.0`, hai tầng liền kề `d=1.0` có trọng số `1.0`). Weight là giả định hình thức, không phải tốc độ di chuyển hay xác suất tiếp xúc đã hiệu chỉnh.
- Với floor đích `f` có `N_f > 0`, gọi `V(f)` là các floor hàng xóm qua cạnh hợp lệ có `N_g > 0`:
  - `local_prevalence_f = I_f / N_f`
  - `W_f = Σ_{g ∈ V(f)} w_fg`; nếu `W_f = 0` thì `neighbor_prevalence_f = 0` (không chia 0)
  - `neighbor_prevalence_f = (Σ_{g ∈ V(f)} w_fg * (I_g / N_g)) / W_f`
  - `infection_pressure_f = beta * (local_prevalence_f + alpha_v * neighbor_prevalence_f)`
  - `alpha_v = vertical_coupling_alpha` hữu hạn, `>= 0`; đề xuất mặc định `0.0` = tắt coupling (trùng baseline); muốn bật phải đặt tường minh `> 0` sau approval.
- Nếu `alpha_v = 0.0`, implementation tương lai phải trả kết quả **giống hệt** baseline P3-02C (cùng công thức local, cùng thứ tự, không thay đổi do làm tròn thêm).
- Floor `N_f = 0`: bỏ qua công thức pressure, giữ `(0,0,0)` mọi bước.
- Tích phân theo bước giống baseline: dùng snapshot đầu bước cho mọi floor; `raw_infection_f = infection_pressure_f * S_f * dt`; `raw_recovery_f = gamma * I_f * dt`; clamp flow theo `S_f`/`I_f`; explicit Euler; cập nhật đồng bộ tất cả floor; validate finite/không âm/conservation `|S+I+R-N| <= 1e-9 + 1e-9*N`; sau bước mới tính building aggregate `Σ` floor states và ghi như P3-02C. Không có feedback từ aggregate vào floor.

### 6.5. Quy tắc chống double-counting

1. **Một loại node truyền nhiễm:** chỉ floor node; building chỉ là aggregate, không phải node có pressure riêng. Không cộng thêm building-level neighbor pressure vào floor.
2. **Không trộn mode:** floor-mode run chỉ dùng floor graph (nếu Option B được bật); building-mode run giữ nguyên building graph/KAN-23; không chạy đồng thời cả hai graph trong một run.
3. **Một cạnh một lần:** cạnh vô hướng canonical `(min, max)`, mỗi cặp chỉ một edge; cấm self-edge/duplicate edge; trọng số chỉ dùng một lần cho mỗi target-neighbor.
4. **Không double-count floor vào building:** floor states được cập nhật một lần từ floor graph; aggregate building chỉ là tổng sau bước, không tạo thêm flow hay pressure từ aggregate.
5. **Không double-count population/prevalence:** neighbor prevalence là trung bình có trọng số chuẩn hóa bởi `Σw`, không cộng dồn numerator mà không chia; floor `N=0` không tham gia mẫu số.
6. **Synchronous snapshot:** tất cả floor dùng state đầu bước; không dùng state vừa cập nhật trong cùng bước; không cascade trong cùng bước.
7. **Không tự bắc cầu:** chỉ cạnh kề trong danh sách floor của building và trong `vertical_radius_levels`; không tạo cạnh xuyên qua floor không có dữ liệu hoặc cạnh liên building khi chưa có spec riêng.

## 7. Assumptions, parameters và validation (đề xuất cho Option B)

### 7.1. Assumptions

- Mỗi floor là quần thể đồng nhất, trộn đều, kín; dân số cố định theo snapshot trong suốt run; không di chuyển dân cư, không birth/death/waning immunity.
- Cùng `beta`, `gamma`, `dt` cho mọi floor; `alpha_v` và `vertical_radius_levels` áp dụng chung cho mọi building/floor trong run (không cấu hình riêng từng tầng trong proposal).
- `floor_number` là tọa độ level ở convention P3-02A; chênh lệch `floor_number` là đại diện giả định cho mức gần nhau giữa các tầng, **không phải khoảng cách vật lý**.
- Trọng số `1/d_levels` và `alpha_v` là giả định để review; không có dữ liệu hiệu chỉnh. Không tuyên bố đây là mô hình tiếp xúc thực tế.
- Chưa có stairs/elevator/airflow/movement; Option B không mô phỏng các cơ chế đó.
- Nếu không approval, mọi giả định trên không được đưa vào code và baseline local-only tiếp tục áp dụng.

### 7.2. Parameters đề xuất (chưa triển khai)

| Tham số | Ý nghĩa | Mặc định đề xuất | Validation đề xuất |
|---|---|---|---|
| `vertical_coupling_alpha` (`alpha_v`) | Hệ số nhân neighbor prevalence giữa các tầng; `0` = tắt coupling | `0.0` (tắt, giữ baseline) | Hữu hạn, `>= 0`; sai → 400; nếu vắng mặt dùng `0.0` |
| `vertical_radius_levels` | Ngưỡng `d_levels` tối đa để tạo cạnh giữa hai floor kề nhau trong building | `1.0` | Hữu hạn, `> 0`, `<= 10.0` level; sai → 400 |
| `beta`, `gamma`, `dt`, `steps` | Giữ nguyên công thức/tham số P3-02C/building-level | Theo request `/run` hiện tại | Giữ nguyên validation hiện có |
| `radius_m` | Không dùng cho Option B (không có inter-building floor edge) | Giữ contract `/run` hiện tại | Vẫn validate finite, `> 0`, `<= 5000` như P3-02C; không ảnh hưởng kết quả Option B |

- Hình dạng API cụ thể (field optional trên `/run` hay object riêng) **chưa chốt**; nếu được duyệt phải thống nhất trước khi code. Không thêm field nào vào request `/run` hiện tại nếu chưa approval.
- Nếu duyệt dùng `simulation_config` JSON để lưu cấu hình chuẩn hóa; replay cùng config → 200, khác config → 409 như hiện tại; run cũ không có field → baseline.
- Không có migration DB cho Option B nếu chỉ suy ra cạnh từ `floors`; dữ liệu vật lý/stairs/elevator sau này sẽ cần migration và spec riêng.

### 7.3. Validation và error mapping đề xuất (khi được duyệt triển khai)

| Trường hợp | Kết quả đề xuất |
|---|---|
| `vertical_coupling_alpha` âm/NaN/∞ hoặc `vertical_radius_levels <= 0`/NaN/∞/`> 10.0` | 400, không chạy/không ghi |
| `alpha_v = 0` / không cung cấp coupling config | Chạy baseline P3-02C, kết quả giống hệt |
| Floor state thiếu/không khớp building hoặc floor không thuộc building run | 409 consistency như P3-02C |
| Floor `N_f = 0` | Inert `(0,0,0)` mọi bước, không chia 0, không đóng góp neighbor prevalence |
| Cạnh self/trùng/khác building/không thuộc run (nếu engine nhận edge list nội bộ) | 400 validation hoặc lỗi internal rõ ràng; không chạy/không ghi |
| `W_f = 0` (không có hàng xóm hợp lệ) | `neighbor_prevalence_f = 0`, không chia 0 |
| Giá trị trung gian/overflow/non-finite hoặc conservation lệch | 500 ẩn chi tiết (NumericalInstability), rollback sạch |
| Vượt giới hạn tài nguyên hiện có (`MAX_BUILDINGS=500`, `MAX_FLOORS=1_000`, rows `<= 250_000`, `steps`/duration) | 400 trước khi chạy/ghi |
| Replay run completed cùng config/khác config | 200 counts / 409 như hiện tại |
| Building-level run hoặc client không gửi coupling config | Hoàn toàn không đổi hành vi/contract |

- Resource: cạnh Option B tối đa `F - B` nên không làm tăng bậc hai; vẫn giữ giới hạn rows của P3-02C (floor points + building aggregate points). Nếu tương lai thêm cạnh inter-building, phải thêm giới hạn edge/row riêng và spec mới.

## 8. Test plan đề xuất (chỉ khi Option B được duyệt)

### 8.1. Unit test engine

- Baseline regression: `alpha_v = 0` hoặc không có coupling trả kết quả bằng đúng P3-02C (floor points và building aggregates).
- Seed ở một floor làm floor kề tăng infected ở bước kế tiếp, không làm tăng trong cùng bước (synchronous); floor cách xa hơn ngoài `vertical_radius_levels` không bị lây.
- Không lây giữa hai building khác nhau dù floor cùng `floor_number`; không có inter-building edge.
- Mezzanine/ground/upper: `d_levels` và weight `1/d_levels` đúng (ví dụ `d=0.5` weight 2, `d=1.0` weight 1); floor `N=0` inert và không làm loãng neighbor prevalence.
- Conservation từng floor và aggregate building mọi bước; non-negative/finite; aggregate = tổng floor; building aggregate không feedback.
- Deterministic, permutation-invariant; tổng trọng số bằng 0 không chia 0; overflow/numerical → `NumericalInstability`.
- Validate tham số `alpha_v`, `vertical_radius_levels`; edge self/duplicate/foreign building/duplicate list; resource limits.

### 8.2. Integration test (PostGIS/API)

- Bật Option B (khi được duyệt) với 2 floor cùng building: seed floor dưới → floor trên nhận lây bước sau; floor building khác không lây; ghi đủ floor results + aggregate building; conservation DB.
- `alpha_v = 0` hoặc thiếu field → kết quả DB giống hệt baseline P3-02C.
- Validation 400 cho tham số sai; consistency 409; replay 200/409; building-level regression không đổi.
- `radius_m` khác nhau vẫn cho kết quả giống nhau trong floor mode Option B (vì không inter-building coupling).
- Nếu có API/field mới, cập nhật OpenAPI và test OpenAPI tương ứng sau approval.

## 9. Data limitations và diễn giải

- Chưa có dữ liệu vận hành thực tế (cầu thang, thang máy, lịch sử sử dụng, thời gian lưu trú, thông gió, ca bệnh theo tầng) để mô hình hóa hoặc hiệu chỉnh inter-floor transmission.
- `elevation_m`/`floor_area_m2` không đủ/không dùng để thay thế khoảng cách vật lý; `floor_number` chỉ là level convention.
- Option B chỉ là kịch bản giả định có tham số; kết quả không được diễn giải là dự phóng lây nhiễm thực tế hoặc khuyến nghị y tế.
- Building aggregate từ floor mode là tổng các đường cong floor; ngay cả khi bật coupling, không được dùng để khẳng định chính xác cơ chế tiếp xúc thực tế.
- Nếu dữ liệu còn thiếu, phương án đúng theo plan là giữ baseline đơn giản và ghi rõ giới hạn ở tài liệu/UI/ANSWERS.

## 10. Điều kiện approval trước khi triển khai

Cần người dùng/reviewer chủ động quyết định tối thiểu các điểm sau trước khi có code/migration/API cho P3-02D:

1. Chọn Option A (giữ baseline local-only, không code coupling) hay chấp thuận Option B để triển khai.
2. Nếu chấp thuận Option B: chốt công thức pressure `beta * (local + alpha_v * neighbor)`, cách tính `d_levels`/weight `1/d_levels`, adjacency chỉ giữa floor kề nhau theo danh sách floor trong building, và `vertical_radius_levels`.
3. Chốt default/range tham số (`vertical_coupling_alpha`, `vertical_radius_levels`) và hình dạng field API `/run`/`simulation_config`; xác nhận mặc định tắt coupling (`alpha_v = 0`) để không đổi baseline.
4. Xác nhận không cần migration cho Option B (chỉ JSON config) hoặc yêu cầu bổ sung dữ liệu vật lý nếu muốn mô hình khác.
5. Xác nhận validation/error mapping và test plan mục 7–8; xác nhận giới hạn diễn giải mục 9.

Nếu không có approval cho mục 1–5: **không triển khai coupling**, giữ baseline P3-02C và chỉ cập nhật tài liệu/limitations.

## 11. Trạng thái triển khai

- Chưa thêm migration, engine, API, cấu hình, test code hay OpenAPI cho P3-02D.
- Baseline P3-02C local-only vẫn là hành vi duy nhất được triển khai.
- Plan P3-02D: các ô đánh giá dữ liệu, định nghĩa đề xuất, so sánh phương án và ghi limitations được cập nhật bằng tài liệu này; ô triển khai coupling vẫn để trống chờ approval.
