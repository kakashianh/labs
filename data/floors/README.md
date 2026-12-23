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

`floor-synthetic-demo.json` contains only the fictional floor/population template. It deliberately contains **no building IDs**. Never attach its data to an existing OSM building.

### Neon-only demo flow

The protected backend route creates, in one database transaction:

- One synthetic region with a schematic PostGIS boundary.
- Two synthetic buildings with `osm_type = 'synthetic'`, NULL OSM IDs, and external IDs scoped to `synthetic:p3-02g:<run-id>:`.
- Three floors and version-1 population snapshots per building.
- Explicit `SYNTHETIC:P3-02G:<run-id>` provenance. Snapshots remain `unverified` in storage. The floor readiness/initializer path permits them only as a synthetic demo fixture when the building has a matching `synthetic_demo_run_id` and every snapshot has the exact run-scoped provenance. This does not mark synthetic values as real-world verified population.

The migration adds a separate synthetic identity type and a run registry. Existing `way`/`relation` rows remain valid and are not rewritten. Provisioning is disabled unless the deployed API has a `P3_02G_PROVISIONING_TOKEN` secret of at least 32 characters. The token must be supplied only to a trusted one-off runner and must never be put in frontend code, browser storage, or a public environment variable.

The runner has no database connection and requires only a deployed HTTPS API URL, a stable run UUID, the synthetic center coordinates, and the provisioning token. The backend is the canonical source for the two demo population profiles; the JSON file is a fixture manifest, and the runner compares every returned floor population against it (not merely the building total). A changed manifest fails closed until the backend profile is deliberately updated too. Reuse the same run UUID to retry provisioning; reusing it with a different provisioning payload returns HTTP 409. On idempotent replay, the API checks all six floors and version-1 snapshots for exact population, unverified status, and run-scoped provenance before returning success. Region, buildings, floors, and population snapshots commit atomically. The simulation initialization request uses the same run UUID as its idempotency key and skips a simulation run that is already completed.

Example environment for a trusted runner process (do not commit these values):

```bash
API_BASE_URL=https://<deployed-api-host>
P3_02G_PROVISIONING_TOKEN=<deployment-secret>
P3_02G_RUN_ID=<stable-uuid-for-this-demo>
P3_02G_CENTER_LONGITUDE=<schematic-longitude>
P3_02G_CENTER_LATITUDE=<schematic-latitude>
node scripts/demo/run_floor_synthetic_demo.mjs
```

The center coordinates only place schematic demo geometry; they are not copied from or linked to real building records. The runner refuses localhost and non-HTTPS endpoints and does not read `DATABASE_URL`.

**Safety:** do not execute the runner until the migration has been deployed to the existing Neon `production` branch and the API deployment has the secret configured. No new Neon branch/database is required. An opt-in cleanup endpoint is available at `DELETE /api/v1/internal/p3-02g/synthetic-demo/runs/<run-id>`, protected by the same secret. It deletes only the exact run's floor simulation, snapshots, floors, buildings, run registry, and synthetic region in one transaction. It refuses cleanup if any simulation state or result references the run's synthetic buildings/floors from outside the owned floor simulation, or if the owned simulation contains non-owned buildings/floors. Never call cleanup for a run that should be retained.

The deterministic initial infection seed is two persons on the first floor of the first building; all other floors start with zero infected and recovered. The script prints the resulting `simulation_id` for loading in the frontend. These values are fictional teaching data, not measured occupancy, census data, or epidemiological observations.
