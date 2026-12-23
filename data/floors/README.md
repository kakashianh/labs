# P3-02B — Floor population import template and example

Files:

- `floor-import.template.json` — empty template for `POST /api/v1/floors/import`.
- `floor-import.example.json` — small **illustrative** dataset for 2 real Ingolstadt AOI
  buildings (`way/184065664`, `way/188584199`). Counts are invented demo values
  (12 + 8 = 20 and 9 + 5 = 14), **not measured**, **not derived from geometry,
  building height, floor area or LOD3**. Keep that limitation visible when using it.

## Field rules (approved P3-02A decisions, 2026-12-23)

- `source_type` (floor record): `manual_entry`, `survey`, `bim`, `cad`,
  `owner_record`, `other`.
- Snapshot `population_source_type` (optional; defaults to envelope `source_type`):
  `manual_entry`, `survey`, `owner_record`, `other`. If the envelope uses `bim`
  or `cad`, each floor must give a snapshot `population_source_type`.
- `source_reference` (envelope, floor or snapshot) must not be blank. Every
  value needs a traceable source. No value is inferred.
- `floor_number`: `0` = Ground, positive integers = upper floors (`1`, `2`, ...),
  negative integers = basement (`-1` = B1, `-2` = B2), `.5` only for mezzanine
  (`0.5` between Ground and 1, `1.5` between 1 and 2). Numeric with one decimal.
- `kind`: `ground`, `upper`, `basement`, `mezzanine` and must match
  `floor_number`.
- `label`: non-blank display label, unique inside the building.
- `population` per floor: integer `>= 0` (0 is allowed for an empty floor).
- `notes` on an import floor is stored on both the floor record and its initial
  population snapshot.
- `population` per building: positive whole number and must equal the **exact**
  sum of its floor populations. Because floor populations are integers, a
  fractional building population never matches. Any mismatch rejects the whole
  import with HTTP 400 and inserts nothing.
- `elevation_m`: optional, finite metres; `floor_area_m2`: optional, `> 0` and
  finite. Neither is used to infer population.
- Import is all-or-nothing. A duplicate `floor_number`/`label` inside the
  request returns HTTP 400; one already stored for that building returns HTTP
  409. In both cases nothing is inserted.
- Imported snapshots start with `verification_status = "unverified"`. A
  building is eligible for floor mode only after every floor's latest snapshot
  is `verified` and the total matches the building population exactly.
- `dataset_reference` is import metadata echoed in the import response; it is
  not stored in a separate column. The persisted provenance is the envelope /
  floor `source_type` + `source_reference` + `captured_at` on the floor record,
  and the snapshot `population_source_type` + `population_source_reference` +
  `population_captured_at` on each population snapshot. `GET .../floors` shows
  the latest snapshot's provenance.

## Demo workflow (curl)

```bash
API=http://127.0.0.1:8000

# 1) Import floors + initial population snapshots (all unverified).
curl -sS -X POST "$API/api/v1/floors/import" \
  -H 'content-type: application/json' \
  --data @data/floors/floor-import.example.json

# 2) Inspect floors, latest snapshots, and coverage status.
curl -sS "$API/api/v1/buildings/5e372bf2-7abd-4ecc-b830-e64101a69f3f/floors"

# 3) Review/verify each snapshot (replace FLOOR_ID from the response).
curl -sS -X POST "$API/api/v1/floors/FLOOR_ID/population/1/verify" \
  -H 'content-type: application/json' \
  -d '{"verification_status":"verified"}'

# 4) Check floor-mode readiness against the building population (20).
curl -sS -X POST "$API/api/v1/buildings/5e372bf2-7abd-4ecc-b830-e64101a69f3f/floors/validate-population" \
  -H 'content-type: application/json' \
  -d '{"population":20}'
# -> floor_mode_eligible: true, reasons: [] when complete + verified + exact match

# Manual entry alternative (no import):
#   POST   $API/api/v1/buildings/{building_id}/floors      (floor metadata + provenance)
#   PUT    $API/api/v1/floors/{floor_id}/population         (append snapshot version, unverified)
#   POST   $API/api/v1/floors/{floor_id}/population/{v}/verify {"verification_status":"verified"|"rejected"}
```

## Current limitations

- The example uses demo counts only; replace them with reviewed, sourced data
  before using floor mode in any analysis.
- No floor-mode run/preview is created in P3-02B; floor-level SIR is P3-02C.
- A new population version starts `unverified` and blocks floor mode until it
  is reviewed again. Building population remains per-run manual input (no
  global building population table).

## P3-02G synthetic floor demo fixture

`floor-synthetic-demo.json` is a separate, opt-in local/demo fixture:

- 2 AOI building footprints, 3 floors each; synthetic building totals are 40 and 30 (floor totals match exactly).
- The values were generated from scratch with seed `20261223`; `source_type` is `other` and the provenance begins with `SYNTHETIC:`.
- These are fictional teaching/demo values, not measured occupancy, census data, or epidemiological observations. They are not inferred from footprints, height, floor area, or LOD3.
- Do not import this fixture into production/Neon or use it for research claims. Use a local/dev database only and review the API's snapshot verification workflow as a demo-fixture review, not real-world validation.
- Initial infected/recovered seeds are intentionally supplied at simulation initialization, not represented as observed case data in this import fixture.

Import only after confirming the API points to a local/dev database:

```bash
curl -sS -X POST "$API/api/v1/floors/import" \
  -H 'content-type: application/json' \
  --data @data/floors/floor-synthetic-demo.json
```


### Run the full local demo

From the repository root, with the backend connected to a **disposable local/dev
PostGIS database**:

```bash
node scripts/demo/run_floor_synthetic_demo.mjs
```

The script imports this fixture, verifies each version-1 snapshot as a
demo-fixture review, validates the exact building population totals, initializes
floor mode, and runs 30 steps. It refuses a non-loopback API host and requires `DATABASE_URL` (process environment or root `.env`) to point to a loopback PostgreSQL/PostGIS host. This prevents accidentally importing synthetic values into Neon or another remote database. Use a clean
local/dev database: the script does not delete existing data, and re-importing
the same fixture into the same database is rejected by floor uniqueness rules.
Never run it against Neon/production.

The deterministic seed is two initially infected persons on the first floor of
the first building; every other floor starts with zero infected and recovered.
The script prints the resulting `simulation_id` for loading in the frontend.
