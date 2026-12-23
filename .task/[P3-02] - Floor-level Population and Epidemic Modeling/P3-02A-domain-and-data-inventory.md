# P3-02A — Domain and data inventory + floor domain proposal

Ngày: 2026-12-23. Trạng thái: **đã chốt 7 quyết định theo đề xuất ngày 23/12/2026** — migration/API/template triển khai ở P3-02B (`ANSWERS.md`, mục P3-02B); nội dung inventory/đề xuất gốc giữ nguyên để truy vết.

Nguồn kiểm kê:

- `backend/src/db/migrations/*.sql` (6 migration, chạy tự động bằng `sqlx::migrate!` trong `backend/src/db/mod.rs`)
- `backend/src/routes/*.rs`, `backend/src/simulation/*.rs`, `backend/docs/sir-model.md`, `backend/docs/spatial-sir.md`
- `frontend/src/services/spatial-simulation*.ts`, `frontend/src/components/simulation/SpatialSimulationLaunch.tsx`, `frontend/src/components/map/BuildingInfoPanel.tsx`
- API live `http://127.0.0.1:8000` (chỉ GET): `/api/v1/regions`, `/api/v1/buildings`, `/api/v1/buildings/{id}`, `/api/v1/simulations/{id}`
- `data/ingolstadt/processed/manifest.json`, `README.md`, `docs/rollback-p3-00.md`
- `backend/openapi/openapi.json`

> Không truy vấn trực tiếp PostgreSQL được trong phiên này (không có `psql`/driver trên máy); schema lấy từ migration + code SQL, trạng thái runtime lấy qua API GET. Các bảng/cột dưới đây là hợp đồng schema hiện có trong repo.

---

## 1. Inventory schema hiện tại

### 1.1. Tổng quan bảng

| Bảng | Migration | Vai trò hiện tại | Có dữ liệu floor? |
| --- | --- | --- | --- |
| `app_meta` | `20260101000000_init_schema.sql` | key/value, `schema_version = 1` | Không |
| `regions` | `20261112000000_create_postgis_regions_and_buildings.sql` | vùng nghiên cứu, boundary EPSG:4326 | Không |
| `buildings` | `20261112000000_create_postgis_regions_and_buildings.sql` | footprint OSM, gắn region | Không |
| `simulation_runs` | `20261117000000_...` + `20261117010000_...` | đầu run, request payload, config, status | Không |
| `simulation_building_states` | `20261117000000_...` | population + S/I/R ban đầu theo building, theo run | Không |
| `simulation_building_exclusions` | `20261117000000_...` | building bị loại khỏi run, hiện chỉ `missing_population` | Không |
| `simulation_building_results` | `20261117010000_...` | chuỗi S/I/R theo building + time step | Không |
| `building_model_assets` | `20261208000000_create_building_model_assets.sql` | metadata LOD3 (P3-01C), không chứa dân số | Không |

Live API: 1 region `ing-aoi-demo-01` (`37c88f26-3b79-40de-b9ae-35826ee7b27d`), **387 buildings** (`pagination.total = 387`), ví dụ building `5e372bf2-7abd-4ecc-b830-e64101a69f3f` (`way/184065664`).

### 1.2. `regions`

| Cột | Kiểu | Ràng buộc |
| --- | --- | --- |
| `id` | UUID | PK, `gen_random_uuid()` |
| `code` | VARCHAR(64) | NOT NULL, UNIQUE |
| `name` | VARCHAR(255) | NOT NULL |
| `description` | TEXT | nullable |
| `boundary_method` | VARCHAR(64) | NOT NULL |
| `source_reference` | TEXT | nullable |
| `boundary` | `geometry(MultiPolygon, 4326)` | NOT NULL, GiST index |
| `created_at`, `updated_at` | TIMESTAMPTZ | NOT NULL, default `NOW()` |

### 1.3. `buildings`

| Cột | Kiểu | Ràng buộc |
| --- | --- | --- |
| `id` | UUID | PK |
| `external_id` | VARCHAR(128) | NOT NULL, UNIQUE (`way/{id}` / `relation/{id}`) |
| `osm_type` | VARCHAR(16) | CHECK `'way'`/`'relation'` |
| `osm_id` | BIGINT | nullable, chỉ có với relation |
| `osm_way_id` | BIGINT | nullable, chỉ có với way |
| `region_id` | UUID | NOT NULL, FK → `regions.id` ON DELETE RESTRICT |
| `name` | TEXT | nullable |
| `building_type` | TEXT | nullable |
| `footprint` | `geometry(MultiPolygon, 4326)` | NOT NULL, GiST + GiST trên `(footprint::geography)` |
| `created_at`, `updated_at` | TIMESTAMPTZ | NOT NULL, default `NOW()` |

**Không có cột `population`, `height`, `levels`, `floors`, `occupancy`.** API `GET /api/v1/buildings` và `GET /api/v1/buildings/{id}` chỉ trả `id, region_id, external_id, name, building_type, geometry`.

### 1.4. `simulation_runs`

| Cột | Kiểu | Ràng buộc |
| --- | --- | --- |
| `id` | UUID | PK |
| `request_id` | UUID | NOT NULL, UNIQUE (idempotency key) |
| `request_payload` | JSONB | NOT NULL — lưu nguyên payload `initialize` |
| `population_source` | VARCHAR(32) | NOT NULL, default `'manual'`, CHECK chỉ cho `'manual'` |
| `status` | VARCHAR(24) | NOT NULL, default `'initialized'`, CHECK `('initialized','completed')` |
| `simulation_config` | JSONB | nullable — request `run` + `risk_classification` |
| `created_at`, `completed_at` | TIMESTAMPTZ | `created_at` NOT NULL; `completed_at` nullable |

- Không có cột `mode` (building/floor). Không có `region_id` trên run; vùng suy ra từ buildings trong run.
- `population_source` bị CHECK cứng chỉ `'manual'` ở mức DB.
- Live: run `5a637a2b-4b46-4624-812c-5b761e9eb512` — `status = completed`, `population_source = manual`, 30 eligible buildings, 0 excluded, 41 time steps, 1 230 result points. Run demo cũ `92735171-a609-4ca3-aa9f-fc356bfee471` trong `docs/rollback-p3-00.md` trả `404` (không còn trong DB hiện tại).

### 1.5. `simulation_building_states` (nơi duy nhất lưu population)

| Cột | Kiểu | Ràng buộc |
| --- | --- | --- |
| `simulation_id` | UUID | FK → `simulation_runs.id` ON DELETE CASCADE |
| `building_id` | UUID | FK → `buildings.id` ON DELETE RESTRICT |
| `population` | DOUBLE PRECISION | NOT NULL, CHECK `> 0` và hữu hạn |
| `initial_s`, `initial_i`, `initial_r` | DOUBLE PRECISION | NOT NULL, CHECK `>= 0` và hữu hạn |
| `created_at` | TIMESTAMPTZ | NOT NULL, default `NOW()` |

- PK `(simulation_id, building_id)`; index `(building_id, simulation_id)`.
- CHECK conservation: `abs((initial_s + initial_i + initial_r) - population) <= 1e-9 + 1e-9 * population`.
- **Đây là population theo từng run**, snapshot tại thời điểm initialize, không phải bảng dân số gốc của building. Không có bảng population toàn cục cho building.

### 1.6. `simulation_building_exclusions`

| Cột | Kiểu | Ràng buộc |
| --- | --- | --- |
| `simulation_id` | UUID | FK → `simulation_runs.id` ON DELETE CASCADE |
| `building_id` | UUID | FK → `buildings.id` ON DELETE RESTRICT |
| `reason_code` | VARCHAR(64) | CHECK chỉ `'missing_population'` |
| `created_at` | TIMESTAMPTZ | NOT NULL |

PK `(simulation_id, building_id)`.

### 1.7. `simulation_building_results` (time series)

| Cột | Kiểu | Ràng buộc |
| --- | --- | --- |
| `simulation_id` | UUID | FK → `simulation_runs.id` ON DELETE CASCADE |
| `building_id` | UUID | FK → `buildings.id` ON DELETE RESTRICT |
| `time_step` | INTEGER | NOT NULL, CHECK `>= 0` |
| `time` | DOUBLE PRECISION | NOT NULL, CHECK `>= 0` hữu hạn |
| `susceptible`, `infected`, `recovered` | DOUBLE PRECISION | NOT NULL, CHECK `>= 0` hữu hạn |
| `created_at` | TIMESTAMPTZ | NOT NULL |

- PK `(simulation_id, building_id, time_step)`.
- Index `(simulation_id, time_step, building_id)` và `(building_id, simulation_id)`.
- Không có CHECK conservation ở DB cho results; engine kiểm tra từng bước và chỉ ghi khi toàn bộ run hợp lệ.

### 1.8. `building_model_assets` (P3-01C, tham chiếu)

Metadata LOD3 gắn `building_id` (FK CASCADE), `lod_level` 1–3, `format`, `asset_uri`, provenance, `model_transform`, `version`, `validation_status`. Không dùng cho population/floor; P3-02 phải chạy được khi building không có row ở bảng này.

### 1.9. Population hiện được lưu ở đâu, đơn vị, validation, lifecycle

| Khía cạnh | Hiện trạng |
| --- | --- |
| Nơi lưu | Chỉ trong `simulation_building_states` theo `(simulation_id, building_id)`; giá trị gốc còn nằm trong `simulation_runs.request_payload` (JSONB, mảng `buildings[]`). Không có bảng population theo building. |
| Cách nhập | `POST /api/v1/simulations/initialize` với `{request_id, buildings:[{building_id, population, initial_infected, initial_recovered?}]}`. `initial_recovered` mặc định 0; `initial_s = population - initial_infected - initial_recovered`. |
| Nguồn | Run-level `population_source = 'manual'` (CHECK cứng). Không có source/reference/người nhập/captured_at theo từng giá trị. |
| Đơn vị | `f64` đếm tổng hợp (số người kỳ vọng), **cho phép số lẻ** theo `backend/docs/sir-model.md`; `risk.rs` và kết quả SIR cũng dùng `f64`. |
| Validation | `population` hữu hạn, `> 0`; `initial_infected` bắt buộc khi có population; `initial_i >= 0`, `initial_r >= 0`; `initial_i + initial_r <= population`; `building_id` không trùng và phải tồn tại; building không có population → ghi `simulation_building_exclusions` reason `missing_population`; nếu mọi building bị loại → HTTP 400. |
| Lifecycle | Chỉ tồn tại trong một run; không có API sửa population sau initialize; không có lịch sử dân số building. Run completed có thể nhận thêm `risk_classification` (thresholds) vào `simulation_config`. Idempotency theo `request_id` + so sánh `request_payload`. |
| Frontend | `SpatialSimulationLaunch.tsx` cho nhập tay population / initial infected / initial recovered cho từng building đang chọn; `BuildingInfoPanel.tsx` chỉ hiển thị Population (N) từ kết quả simulation, không có màn hình quản lý dân số building. |
| Tài liệu | README nói population demo có provenance trong `data/ingolstadt/processed/manifest.json` nhưng manifest **không có trường population**; P3-00F checkbox "Nhập population thủ công…" vẫn chưa tick. Thực tế chỉ có dữ liệu population nằm trong run `5a637a2b-…`. Ghi nhận là khoảng trống tài liệu/provenance của P3-00, không tự bịa dữ liệu bù. |
| Không có | Không có population theo tầng, floor area, số tầng, elevation của sàn, hay provenance theo từng building/floor. |

### 1.10. Time steps

- Không có bảng `time_steps` riêng. Time step là cột `time_step INTEGER` trong `simulation_building_results`; `time = time_step × dt` (double), `dt` nằm trong `simulation_config`.
- Mỗi run lưu **toàn bộ** chuỗi từ `time_step = 0` (initial state) đến `steps`; `time_step_count = COUNT(DISTINCT time_step) = steps + 1`.
- Giới hạn engine hiện tại (`sir.rs`, `spatial_sir.rs`): `steps` 1..100 000; `dt > 0`; `dt × steps <= 10 000`; tối đa 500 building/run; tối đa 250 000 dòng kết quả/run (`buildings × (steps + 1)`); radius `> 0` và `<= 5 000 m`.
- API đọc kết quả bắt buộc query `time_step` (số nguyên `>= 0`), trả `404` nếu step không có trong kết quả; `time` lấy từ `MIN(time)` của các dòng ở step đó.
- Kết quả ghi theo batch 500 dòng trong một transaction cùng lúc chuyển `simulation_runs.status = 'completed'`; chạy lại cùng config → replay idempotent (`200`), khác config → `409`.

### 1.11. SIR state và risk/hotspot hiện tại

- State ban đầu: `simulation_building_states.initial_s/i/r` (building level), lưu kèm `population`.
- State theo bước: `simulation_building_results.susceptible/infected/recovered` (building level).
- Engine building-level (`simulation/spatial_sir.rs`): explicit Euler đồng bộ, snapshot đầu bước; infection pressure = `beta × (I_i/N_i + neighbor_prevalence)`; recovery = `gamma × I_i × dt`; clamp flow theo compartment; tolerance conservation `1e-9 + 1e-9 × N`; thứ tự kết quả ổn định theo `(time_step, building_id)`.
- Risk (`simulation/risk.rs`): `ratio = infected / population` (population `> 0`); ngưỡng mặc định `low <= 0.05`, `medium <= 0.15`, còn lại `high`; `risk-v1`, lưu override trong `simulation_config.risk_classification`; population thiếu/0 → `unclassified` (`missing_population` / `zero_population`). Đây là ngưỡng hiển thị của project, không phải ngưỡng y tế.
- Aggregate vùng: tổng infected / tổng population trên các building đã phân loại (có trọng số theo population).
- Hotspot (`routes/spatial_hotspots.rs`, `hotspot-v1`): connected components của building đủ ngưỡng risk trong bán kính `radius_m` (mặc định 100 m), dùng population/infected từ building results + states.
- Không có khái niệm floor, intra-floor, inter-floor, hay mode trong DB/engine/API hiện tại.

### 1.12. API hiện có liên quan

| Endpoint | Ghi chú |
| --- | --- |
| `GET /api/v1/buildings`, `GET /api/v1/buildings/{id}` | footprint/metadata, không population |
| `GET /api/v1/buildings/{id}/neighbors`, `/models`, `GET /api/v1/models` | không liên quan population |
| `POST /api/v1/simulations/sir` | SIR đơn lẻ không lưu DB (population truyền trong request) |
| `POST /api/v1/simulations/initialize` | tạo run building-level, lưu population/state theo building + exclusions |
| `POST /api/v1/simulations/{id}/run` | chạy engine building-level, ghi results, đánh dấu completed |
| `GET /api/v1/simulations/{id}` | summary (status, population_source, counts, completed_at) |
| `GET /api/v1/simulations/{id}/results?time_step=` | kết quả building-level có phân trang |
| `GET /api/v1/simulations/{id}/aggregate?time_step=` | tổng S/I/R/population toàn run hoặc theo region |
| `POST /api/v1/simulations/{id}/risk-classification` | đặt thresholds vào `simulation_config` của run completed |
| `GET /api/v1/simulations/{id}/risk-results`, `/risk-aggregate` | risk building/vùng |
| `GET /api/v1/simulations/{id}/hotspots` | hotspot building-level |

Ghi nhận lỗi nhỏ phát hiện khi inventory: `GET /api/v1/simulations/{id}` trả `completed_at` có dấu ngoặc kép thừa (`2026-12-21"T"12:53:55.432863"Z"`) do chuỗi format trong SQL bị escape dư (`spatial_simulation_run.rs`). Không sửa trong P3-02A.

---

## 2. Đề xuất domain model floor

Nguyên tắc: floor là record dữ liệu gắn `buildings.id`; không lấy từ mesh/LOD3, không suy từ diện tích/số tầng/height; population tầng là dữ liệu nhập có provenance; building-level SIR giữ nguyên làm baseline/fallback.

### 2.1. Floor

Bảng `floors`:

| Cột | Kiểu | Ràng buộc / ghi chú |
| --- | --- | --- |
| `id` | UUID | PK, `gen_random_uuid()` |
| `building_id` | UUID | NOT NULL, FK → `buildings.id` ON DELETE RESTRICT |
| `floor_number` | NUMERIC(6,1) | NOT NULL — quy ước ở mục 2.5 |
| `kind` | VARCHAR(16) | NOT NULL, CHECK `('basement','ground','upper','mezzanine')` |
| `label` | TEXT | NOT NULL — nhãn hiển thị ("Ground", "1", "B1", "Mezzanine") |
| `elevation_m` | DOUBLE PRECISION | nullable; cao độ sàn (m) so với ellipsoid/vertical reference đã chốt; chỉ ghi khi có nguồn, không suy từ height |
| `floor_area_m2` | DOUBLE PRECISION | nullable; chỉ nhận khi được cung cấp/đo, CHECK `> 0` và hữu hạn; **không dùng để suy population** |
| `source_type` | VARCHAR(32) | NOT NULL — `manual_entry`, `survey`, `bim`, `cad`, `owner_record`, `other` |
| `source_reference` | TEXT | NOT NULL — nguồn/tài liệu/người cung cấp |
| `captured_at` | TIMESTAMPTZ | nullable — thời điểm thu thập/khảo sát nếu có |
| `notes` | TEXT | nullable |
| `created_at`, `updated_at` | TIMESTAMPTZ | NOT NULL, default `NOW()` |
| UNIQUE | `(building_id, floor_number)` | một tầng một số trong cùng building |
| UNIQUE | `(building_id, label)` | tránh nhãn trùng trong cùng building |
| UNIQUE | `(id, building_id)` | hỗ trợ composite FK nếu cần |
| CHECK kind ↔ floor_number | `ground ↔ = 0`; `basement ↔ < 0` (nguyên); `upper ↔ > 0` (nguyên); `mezzanine ↔ phần lẻ 0.5` | đảm bảo convention |

Index: `floors_building_id_idx (building_id)`.

### 2.2. Floor population snapshot

Bảng `floor_population_snapshots` (append-only, có version; không ghi đè giá trị cũ):

| Cột | Kiểu | Ràng buộc / ghi chú |
| --- | --- | --- |
| `id` | UUID | PK |
| `floor_id` | UUID | NOT NULL, FK → `floors.id` ON DELETE RESTRICT |
| `version` | INTEGER | NOT NULL, CHECK `>= 1` |
| `population` | INTEGER | NOT NULL, CHECK `>= 0` — dân số tầng là số nguyên không âm |
| `verification_status` | VARCHAR(16) | NOT NULL, default `'unverified'`, CHECK `('unverified','verified','rejected')` |
| `source_type` | VARCHAR(32) | NOT NULL — `manual_entry`, `survey`, `owner_record`, `other` |
| `source_reference` | TEXT | NOT NULL |
| `captured_at` | TIMESTAMPTZ | nullable |
| `notes` | TEXT | nullable |
| `created_at` | TIMESTAMPTZ | NOT NULL, default `NOW()` |
| UNIQUE | `(floor_id, version)` | mỗi tầng nhiều snapshot version |

Quy tắc:

- Snapshot không UPDATE/DELETE; sửa dân số = thêm version mới (`max(version)+1`).
- `population = 0` hợp lệ ở cấp tầng (tầng trống) nhưng tổng building vẫn phải `> 0` để chạy SIR.
- Không tự sinh snapshot cho floor thiếu dữ liệu. Building `missing` = không có floor; `partial` = có floor nhưng thiếu snapshot hoặc thiếu tầng so với danh sách khai báo; `unverified` = snapshot chưa được `verified`.
- Trạng thái hiển thị/kiểm tra được suy ra từ dữ liệu (không lưu cờ tổng hợp ở `buildings`) và trả trong API floor list.

### 2.3. Floor epidemic state (theo run)

Bảng `simulation_floor_states` (initial state theo run, song song `simulation_building_states`):

| Cột | Kiểu | Ràng buộc |
| --- | --- | --- |
| `simulation_id` | UUID | FK → `simulation_runs.id` ON DELETE CASCADE |
| `floor_id` | UUID | FK → `floors.id` ON DELETE RESTRICT |
| `population_snapshot_id` | UUID | FK → `floor_population_snapshots.id` ON DELETE RESTRICT |
| `population` | INTEGER | NOT NULL, CHECK `>= 0` — copy từ snapshot tại initialize (immutable trong run) |
| `initial_s`, `initial_i`, `initial_r` | DOUBLE PRECISION | NOT NULL, CHECK `>= 0` hữu hạn |
| `created_at` | TIMESTAMPTZ | NOT NULL |

- PK `(simulation_id, floor_id)`.
- CHECK conservation: `abs((initial_s + initial_i + initial_r) - population) <= 1e-9 + 1e-9 * population`.
- `initial_s = population - initial_i - initial_r` phải `>= 0`.
- Building trong run floor-mode phải có `simulation_building_states` tương ứng (population building lưu ở đó, bằng tổng floor population); exclusions giữ nguyên cho building không đủ dữ liệu (reason mới có thể thêm `incomplete_floor_data`, `unverified_floor_data`, `floor_population_mismatch` — cần review).

Bảng `simulation_floor_results`:

| Cột | Kiểu | Ràng buộc |
| --- | --- | --- |
| `simulation_id` | UUID | FK → `simulation_runs.id` ON DELETE CASCADE |
| `floor_id` | UUID | FK → `floors.id` ON DELETE RESTRICT |
| `time_step` | INTEGER | NOT NULL, CHECK `>= 0` |
| `time` | DOUBLE PRECISION | NOT NULL, CHECK `>= 0` hữu hạn |
| `susceptible`, `infected`, `recovered` | DOUBLE PRECISION | NOT NULL, CHECK `>= 0` hữu hạn |
| `created_at` | TIMESTAMPTZ | NOT NULL |

- PK `(simulation_id, floor_id, time_step)`.
- Index `(simulation_id, time_step, floor_id)` và `(floor_id, simulation_id)`.
- Cùng cấu trúc/ngữ nghĩa với `simulation_building_results`; `time_step` và `time` khớp 1-1 với building results cùng run.

### 2.4. Quan hệ

```text
regions (1) ── (N) buildings (1) ── (N) floors (1) ── (N) floor_population_snapshots
                                  │
simulation_runs (1) ── (N) simulation_building_states (1 per building)
        │                ├── (N) simulation_building_exclusions
        │                ├── (N) simulation_building_results (aggregate từ floor khi mode=floor)
        │                └── (N) simulation_floor_states ── floors (N)
        └── (N) simulation_floor_results
```

- Identity floor = `floors.id` UUID ổn định; khóa nghiệp vụ trong building = `(building_id, floor_number)`.
- `floor_id` không phụ thuộc LOD3/asset; building không có LOD3 vẫn có floor.
- Floor không lưu `simulation_id`; state/results tách riêng theo run và thời gian để không ghi đè dữ liệu gốc.

### 2.5. Convention đánh số tầng (đề xuất chốt)

| Tầng | `floor_number` | `kind` | `label` gợi ý |
| --- | --- | --- | --- |
| Hầm 2 | `-2` | `basement` | `B2` |
| Hầm 1 | `-1` | `basement` | `B1` |
| Tầng trệt (Erdgeschoss) | `0` | `ground` | `Ground` |
| Mezzanine trên trệt (nếu có) | `0.5` | `mezzanine` | `Mezzanine` |
| Tầng 1 (trên trệt) | `1` | `upper` | `1` |
| Tầng 2 | `2` | `upper` | `2` |
| Mezzanine giữa tầng 1 và 2 (nếu có) | `1.5` | `mezzanine` | `Mezzanine` |

- Số dương = trên trệt, 0 = trệt, số âm = hầm; 1 = "tầng 1" kiểu Việt Nam/Đức thông dụng (first floor above ground), không phải tầng trệt.
- Số nguyên bắt buộc cho `ground`/`upper`/`basement`; phần lẻ duy nhất được phép là `.5` và chỉ cho `mezzanine` (đặt giữa hai tầng nguyên kề nhau). Không dùng `.2/.3/...`.
- `label` là nhãn hiển thị, không dùng để suy `floor_number`; ingestion phải cung cấp cả hai và validation kiểm tra khớp `kind` ↔ `floor_number`.
- Thứ tự sắp xếp tầng: `ORDER BY floor_number ASC` (B2 → B1 → Ground → Mezz → 1 → 2).
- Không tự tạo tầng từ `building:levels`, height, footprint hay LOD3. Building chỉ có footprint → 0 floor records, vẫn chạy building-level.
- Cần review: nếu reviewer muốn `floor_number` chỉ là số nguyên, mezzanine sẽ phải thành record phụ có trường thứ tự riêng; đề xuất hiện tại dùng NUMERIC(6,1) để tránh mơ hồ.

### 2.6. Floor mode: population và khởi tạo S/I/R

- Building population trong floor mode: caller cung cấp `population` building như hiện tại; đồng thời mỗi floor cung cấp `floor_id` + `initial_infected` + `initial_recovered` (mặc định 0). `initial_s` từng floor = `population_floor - initial_i - initial_r`.
- Trước khi tạo floor-mode run: mọi floor của building phải có snapshot `verification_status = 'verified'`; `SUM(snapshot.population) = building.population` **chính xác** (integer vs double; không tự cân bằng/phân bổ chênh lệch); mọi floor được chọn phải thuộc đúng building; mọi floor của building phải được khai báo (không bỏ sót tầng) — nếu vi phạm → HTTP 400/409 với reason rõ, không tạo run một phần.
- Không tự chia `initial_infected`/`initial_recovered` từ building xuống floor: thiếu input floor thì reject, không suy diễn.
- Population snapshot được copy vào `simulation_floor_states.population` + `population_snapshot_id`; đổi snapshot sau đó không ảnh hưởng run đã tạo. Population không đổi trong một run (đúng nguyên tắc closed-population hiện tại).
- Khi floor mode: engine chạy từng floor độc lập (intra-floor homogeneous như building-level hiện tại, cùng beta/gamma/dt); **baseline không có coupling giữa các tầng** (không tự lây giữa tầng; P3-02D mới bàn coupling sau approval).
- Sau mỗi bước, aggregate lên building: `S_b = Σ S_f`, `I_b = Σ I_f`, `R_b = Σ R_f`, `N_b = Σ N_f`; ghi aggregate vào `simulation_building_results` (cùng `time_step`/`time`) và chi tiết vào `simulation_floor_results` trong cùng transaction/run. Nhờ vậy các API results/aggregate/risk/hotspots hiện có chạy nguyên trên building aggregate mà không đổi công thức; `simulation_building_states` lưu population/initial aggregate = tổng các floor (khớp với building population đã validate).
- Risk floor (đề xuất P3-02E): `I_f / N_f` khi `N_f > 0`; `N_f = 0` → `unclassified` (`zero_population`); building risk vẫn tính từ aggregate `I_b / N_b` (không lấy trung bình không trọng số). Ngưỡng `risk-v1` chỉ tái sử dụng nếu reviewer xác nhận; không diễn giải là ngưỡng y tế.

---

## 3. Migration design (đề xuất, CHƯA áp dụng)

File đề xuất: `backend/src/db/migrations/20261223000000_create_floor_domain.sql` (chỉ tạo khi được duyệt).

1. `CREATE TABLE floors (...)` + index `(building_id)` + các CHECK/UNIQUE ở mục 2.1.
2. `CREATE TABLE floor_population_snapshots (...)` + index `(floor_id, version)` (UNIQUE đã tạo index) + CHECK.
3. `CREATE TABLE simulation_floor_states (...)` + PK + CHECK + index `(floor_id, simulation_id)`.
4. `CREATE TABLE simulation_floor_results (...)` + PK + index `(simulation_id, time_step, floor_id)`, `(floor_id, simulation_id)`.
5. `ALTER TABLE simulation_runs ADD COLUMN simulation_mode VARCHAR(24) NOT NULL DEFAULT 'building'` + CHECK `simulation_mode IN ('building','floor')`.
6. Nới CHECK `simulation_building_exclusions_reason_check` để thêm reason floor (nếu review chấp nhận danh sách reason mới); giữ `'missing_population'`.
7. (Tuỳ chọn) giữ `population_source` CHECK `'manual'` như hiện tại cho building-level; floor provenance nằm ở `floor_population_snapshots.source_type/source_reference`. Nếu muốn phân biệt run floor mode ở cột nguồn, có thể nới thành `('manual','manual_floor')` nhưng **không bắt buộc** vì đã có `simulation_mode`.

Tính tương thích:

- Chỉ thêm bảng/cột; không DROP, không sửa dữ liệu cũ, không đổi tên cột.
- Mọi run cũ tự nhận `simulation_mode = 'building'` nhờ DEFAULT; không cần backfill.
- Building không có floor rows vẫn chạy y như hiện tại.
- Migration chỉ áp dụng sau review; rollback đơn giản là bỏ migration mới (chưa có dữ liệu floor production) hoặc `DROP TABLE` các bảng mới + drop cột `simulation_mode` nếu cần quay lui trước khi có dữ liệu floor.

### 3.1. DDL sketch (chỉ để review, không phải file migration)

```sql
CREATE TABLE floors (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    building_id UUID NOT NULL REFERENCES public.buildings(id) ON DELETE RESTRICT,
    floor_number NUMERIC(6,1) NOT NULL,
    kind VARCHAR(16) NOT NULL,
    label TEXT NOT NULL,
    elevation_m DOUBLE PRECISION,
    floor_area_m2 DOUBLE PRECISION,
    source_type VARCHAR(32) NOT NULL,
    source_reference TEXT NOT NULL,
    captured_at TIMESTAMPTZ,
    notes TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT floors_kind_check CHECK (kind IN ('basement','ground','upper','mezzanine')),
    CONSTRAINT floors_source_type_check CHECK (source_type IN ('manual_entry','survey','bim','cad','owner_record','other')),
    CONSTRAINT floors_elevation_finite CHECK (elevation_m IS NULL OR (elevation_m = elevation_m AND elevation_m < 'Infinity'::float8 AND elevation_m > '-Infinity'::float8)),
    CONSTRAINT floors_area_check CHECK (floor_area_m2 IS NULL OR (floor_area_m2 > 0 AND floor_area_m2 < 'Infinity'::float8)),
    CONSTRAINT floors_convention_check CHECK (
        (kind = 'ground' AND floor_number = 0)
        OR (kind = 'basement' AND floor_number < 0 AND floor_number = trunc(floor_number))
        OR (kind = 'upper' AND floor_number > 0 AND floor_number = trunc(floor_number))
        OR (kind = 'mezzanine' AND floor_number = trunc(floor_number) + 0.5)
    ),
    CONSTRAINT floors_building_number_unique UNIQUE (building_id, floor_number),
    CONSTRAINT floors_building_label_unique UNIQUE (building_id, label),
    CONSTRAINT floors_id_building_unique UNIQUE (id, building_id)
);

CREATE INDEX floors_building_id_idx ON public.floors (building_id);

CREATE TABLE floor_population_snapshots (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    floor_id UUID NOT NULL REFERENCES public.floors(id) ON DELETE RESTRICT,
    version INTEGER NOT NULL,
    population INTEGER NOT NULL,
    verification_status VARCHAR(16) NOT NULL DEFAULT 'unverified',
    source_type VARCHAR(32) NOT NULL,
    source_reference TEXT NOT NULL,
    captured_at TIMESTAMPTZ,
    notes TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT floor_population_snapshots_version_check CHECK (version >= 1),
    CONSTRAINT floor_population_snapshots_population_check CHECK (population >= 0),
    CONSTRAINT floor_population_snapshots_status_check CHECK (verification_status IN ('unverified','verified','rejected')),
    CONSTRAINT floor_population_snapshots_source_type_check CHECK (source_type IN ('manual_entry','survey','owner_record','other')),
    CONSTRAINT floor_population_snapshots_unique_version UNIQUE (floor_id, version)
);

CREATE TABLE simulation_floor_states (
    simulation_id UUID NOT NULL REFERENCES public.simulation_runs(id) ON DELETE CASCADE,
    floor_id UUID NOT NULL REFERENCES public.floors(id) ON DELETE RESTRICT,
    population_snapshot_id UUID NOT NULL REFERENCES public.floor_population_snapshots(id) ON DELETE RESTRICT,
    population INTEGER NOT NULL CHECK (population >= 0),
    initial_s DOUBLE PRECISION NOT NULL CHECK (initial_s >= 0 AND initial_s < 'Infinity'::float8),
    initial_i DOUBLE PRECISION NOT NULL CHECK (initial_i >= 0 AND initial_i < 'Infinity'::float8),
    initial_r DOUBLE PRECISION NOT NULL CHECK (initial_r >= 0 AND initial_r < 'Infinity'::float8),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (simulation_id, floor_id),
    CONSTRAINT simulation_floor_states_conservation_check
        CHECK (abs((initial_s + initial_i + initial_r) - population) <= 1e-9 + 1e-9 * population)
);

CREATE INDEX simulation_floor_states_floor_idx ON public.simulation_floor_states (floor_id, simulation_id);

CREATE TABLE simulation_floor_results (
    simulation_id UUID NOT NULL REFERENCES public.simulation_runs(id) ON DELETE CASCADE,
    floor_id UUID NOT NULL REFERENCES public.floors(id) ON DELETE RESTRICT,
    time_step INTEGER NOT NULL CHECK (time_step >= 0),
    time DOUBLE PRECISION NOT NULL CHECK (time >= 0 AND time < 'Infinity'::float8),
    susceptible DOUBLE PRECISION NOT NULL CHECK (susceptible >= 0 AND susceptible < 'Infinity'::float8),
    infected DOUBLE PRECISION NOT NULL CHECK (infected >= 0 AND infected < 'Infinity'::float8),
    recovered DOUBLE PRECISION NOT NULL CHECK (recovered >= 0 AND recovered < 'Infinity'::float8),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (simulation_id, floor_id, time_step)
);

CREATE INDEX simulation_floor_results_time_idx ON public.simulation_floor_results (simulation_id, time_step, floor_id);
CREATE INDEX simulation_floor_results_floor_idx ON public.simulation_floor_results (floor_id, simulation_id);

ALTER TABLE public.simulation_runs
    ADD COLUMN simulation_mode VARCHAR(24) NOT NULL DEFAULT 'building',
    ADD CONSTRAINT simulation_runs_mode_check CHECK (simulation_mode IN ('building','floor'));
```

Ghi chú DDL: `floors_elevation_finite` viết bằng so sánh (không dùng `isfinite` cho double precision vì `isfinite` không có cho float8); có thể đơn giản hoá bằng `elevation_m BETWEEN '-1e9' AND '1e9'` khi triển khai thật.

---

## 4. API compatibility và API đề xuất

### 4.1. Giữ nguyên (không đổi contract)

- `GET /api/v1/buildings`, `GET /api/v1/buildings/{id}`: không thêm population giả; nếu sau này trả floor summary thì là field mới tuỳ chọn, không phá client cũ.
- Toàn bộ building-level simulation: `initialize`, `run`, `GET summary`, `results`, `aggregate`, `risk-classification`, `risk-results`, `risk-aggregate`, `hotspots`.
- Behavior cho building không có floor: y hệt hiện tại (building-level path); building thiếu population vẫn bị exclude `missing_population`.

### 4.2. Thay đổi additive

- `simulation_runs.simulation_mode` (`building` default). `GET /api/v1/simulations/{id}` thêm field `simulation_mode` (additive; client cũ bỏ qua được).
- `POST /api/v1/simulations/initialize`:
  - Body building-level hiện tại giữ nguyên 100%; mode mặc định `building`.
  - Đề xuất: thêm field tuỳ chọn `mode: "floor"` và với mỗi building trong floor mode có thêm `floors: [{floor_id, initial_infected, initial_recovered?}]`; population building vẫn là `population` trong building item và phải khớp tổng snapshot floor.
  - Để không phá idempotent replay của run cũ, với mode building phải lưu `request_payload` đúng dạng cũ (không thêm key `mode` mặc định khi serialize payload lưu DB/compare). Đây là chi tiết triển khai P3-02B cần test hồi quy.
  - Phương án thay thế nếu review muốn zero-touch: endpoint mới `POST /api/v1/simulations/initialize-floor` dùng cùng bảng với `simulation_mode='floor'`; ít rủi ro hơn nhưng lặp code initialize.
- `POST /api/v1/simulations/{id}/run`: request/response giữ nguyên; handler rẽ nhánh theo `simulation_mode` của run. Với mode floor, transaction ghi cả `simulation_floor_results` và aggregate `simulation_building_results`; giới hạn tài nguyên mở rộng theo số floor (cần chốt trong P3-02C: ví dụ `MAX_FLOORS` và tổng rows floor + building).
- `simulation_building_exclusions.reason_code`: thêm reason floor nếu cần (`incomplete_floor_data`, `unverified_floor_data`, `floor_population_mismatch`); reason cũ giữ nguyên.

### 4.3. API mới đề xuất (P3-02B/P3-02E)

| Endpoint | Mục đích |
| --- | --- |
| `GET /api/v1/buildings/{building_id}/floors` | danh sách floor (sort `floor_number`), snapshot population hiện tại (version mới nhất), provenance, trạng thái missing/partial/unverified |
| `POST /api/v1/buildings/{building_id}/floors` | tạo floor + snapshot population đầu tiên; validate `building_id` tồn tại, convention số/label, population integer >= 0, source/provenance bắt buộc |
| `PUT /api/v1/floors/{floor_id}/population` | thêm snapshot version mới (append-only), bắt buộc source_type/source_reference; trả version mới |
| `POST /api/v1/floors/import` (tuỳ chọn P3-02B) | import hàng loạt từ template JSON/CSV cho một hoặc nhiều building, có envelope provenance + dataset version; validate toàn bộ trước khi ghi (all-or-nothing transaction) |
| `GET /api/v1/simulations/{simulation_id}/floors?time_step=&building_id=` | state S/I/R theo floor của run floor-mode tại time_step (+ risk `I_f/N_f` nếu được duyệt), chỉ run completed |
| `GET /api/v1/simulations/{simulation_id}/buildings/{building_id}/floor-states?time_step=` | state floor của một building (đúng endpoint gợi ý trong plan) |

Response floor list ví dụ (đề xuất, snake_case theo convention hiện tại):

```json
{
  "data": [
    {
      "floor_id": "uuid",
      "building_id": "uuid",
      "floor_number": 0,
      "kind": "ground",
      "label": "Ground",
      "elevation_m": null,
      "floor_area_m2": null,
      "population": 12,
      "population_version": 1,
      "verification_status": "verified",
      "source_type": "manual_entry",
      "source_reference": "demo-floor-dataset-2026-12-23",
      "captured_at": null
    }
  ],
  "coverage": { "status": "complete", "floor_count": 2, "population_total": 20 }
}
```

- Error code/HTTP theo convention hiện tại: `400` validate (BadRequest), `404` không tồn tại (NotFound), `409` conflict/idempotency (Conflict). Không dùng 422 mới nếu muốn đồng nhất với backend hiện tại.
- Không thêm endpoint trước khi schema/domain proposal được review.

---

## 5. Điểm cần review trước khi code P3-02B

1. `floor_number` dùng `NUMERIC(6,1)` với `.5` cho mezzanine (đề xuất) hay chỉ số nguyên + bảng/trường thứ tự phụ?
2. Floor mode chỉ cho phép khi **tất cả** snapshot `verified` và tổng khớp building population chính xác — có đồng ý không?
3. Building population vẫn là input theo run (không thêm bảng population toàn cục cho building), còn floor population mới có snapshot version? Hay cần bảng population building toàn cục luôn?
4. Aggregate floor → building được ghi vào `simulation_building_results` để giữ nguyên API/risk/hotspot hiện tại — có đồng ý không?
5. Có mở rộng `POST /api/v1/simulations/initialize` với `mode: "floor"` hay tách endpoint `initialize-floor`?
6. Ngưỡng risk `risk-v1` tái sử dụng cho floor risk chỉ sau khi xác nhận; chưa có ngưỡng riêng cho floor.
7. Danh sách `reason_code` bổ sung cho exclusions floor.
8. P3-02B chưa làm: migration chưa được tạo/áp dụng; chưa có code/API/test nào cho floor. Chờ duyệt các điểm trên rồi mới triển khai migration + ingestion.

**Cập nhật 23/12/2026:** user đã chốt cả 7 điểm theo đề xuất. P3-02B đã tạo và áp dụng migration `20261223000000_create_floor_domain.sql` (gồm `simulation_mode`, chưa thêm `reason_code` mới), API floor/population/validate/import, template + ví dụ `data/floors/`, test unit + integration; chi tiết và bằng chứng trong `ANSWERS.md` mục P3-02B.
