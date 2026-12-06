# PP-18 Step 0 — Canonical schema and source-readiness audit

## 1. Audit scope and evidence

This is a read-only repository audit based on the merged `project/Protein3D-PPI` source at the PP-18 audit branch base. It inspects the SQLAlchemy metadata models, Alembic migrations, architecture schema documentation, protein data contract, PP-17 Spark staging implementation, and PP-21 structure repository.

No database connection was made from this audit. Therefore, this document distinguishes verified repository contracts from live database facts that still require a read-only Codespaces snapshot. No migrations, schema changes, UUID creation, or data writes were performed.

## 2. Canonical identity ownership — verified

### 2.1 Canonical protein record

Source: `src/protein3d/metadata/models.py`, class `Protein`; migration `0001_initial_metadata_schema.py`; `docs/architecture/metadata-schema.md`; `docs/architecture/data-contracts/protein.md`.

- Table: `proteins`.
- Primary key: `protein_id`, SQL UUID.
- SQLAlchemy model default: `uuid.uuid4` (application-side UUIDv4 generation).
- The initial migration defines the UUID primary key without a database-side UUID default. Creation must therefore continue through the application/repository path that supplies the UUID; do not assume PostgreSQL generates it.
- `canonical_accession` is nullable convenience metadata, not the primary key.
- `sequence`, `organism_id` are nullable; `provenance` is non-null JSONB.
- The canonical accession index is non-unique. Do not use accession uniqueness as an assumed database invariant.
- Existing contract says the UUID is opaque, immutable, project-owned, and never derived from an external accession.

**Decision:** PP-18 must reuse existing `proteins.protein_id` values. It must not create a second canonical identity registry, derive UUIDs from UniProt/STRING/Ensembl IDs, or treat `canonical_accession` as the internal key.

### 2.2 External identifier mappings

Source: `ProteinIdMapping` in `src/protein3d/metadata/models.py`; migration `0001_initial_metadata_schema.py`; migration `0002_pp15_go_annotations.py`.

Table: `protein_id_mappings`.

| Column | Contract |
|---|---|
| `mapping_id` | UUID primary key; SQLAlchemy application-side `uuid.uuid4` default |
| `protein_id` | Nullable FK to `proteins.protein_id`, ON DELETE RESTRICT |
| `source` | Required external namespace/provider |
| `source_id` | Required original source identifier |
| `source_version` | Required version, default `unspecified` |
| `mapping_status` | Required constrained status |
| `mapping_evidence` | Optional text evidence |
| `canonical_accession` | Nullable field added by PP-15 migration 0002 |

Verified uniqueness: `(source, source_id, source_version)`.

Verified statuses and target constraint:
- `resolved`: protein FK required.
- `merged`: protein FK required.
- `deprecated`: protein FK optional.
- `unresolved` and `ambiguous`: protein FK must be null.

The source identifier and version are retained separately from the internal UUID. PP-14 STRING identity policy remains authoritative; PP-18 must not promote unresolved/ambiguous mappings or infer identity from gene symbols.

**Join implication:** an accepted mapping may connect to a canonical entity through its non-null `protein_id` FK, after validating status and source-specific policy. Do not join by `canonical_accession` alone or discard source namespace/version.

## 3. Existing source association models

### 3.1 AlphaFold / structure associations

Tables:
- `structures`: internal `structure_id` UUID; unique source key intended as `(source, source_structure_id, source_version)`; object URI and source metadata.
- `structure_protein_chains`: `association_id` UUID; FK to `structures` and `proteins`; `chain_id`; optional residue bounds; unique `(structure_id, chain_id)`.

The PP-21 structure repository resolves a structure's target protein by explicit metadata `protein_id` UUID when present, otherwise by an exact `uniprot` mapping with `mapping_status='resolved'`. It requires a canonical protein sequence before chain validation. This is existing behavior and must be treated as an established path to audit, not replaced with a new accession heuristic.

**Schema caveat:** `structures.source_version` is nullable while participating in a PostgreSQL unique constraint. PostgreSQL ordinarily treats NULL values as distinct for unique constraints, so duplicate source keys with NULL versions may not be prevented by that constraint. PP-18 must not silently assume uniqueness for nullable-version rows; check actual data and define an explicit version policy before changing schema.

### 3.2 GO annotations

Table: `go_annotations`, added by migration `0002_pp15_go_annotations`.

- `annotation_id` UUID primary key.
- Required FK `protein_id` to canonical `proteins`.
- Required `term_id`, `aspect` (CHECK: F/P/C), `evidence_code`, `annotation_source`, and `source_version`.
- Optional `qualifier`, `reference`; non-null JSONB `annotation_metadata`.
- Unique constraint across `protein_id, term_id, evidence_code, reference, qualifier, source_version`.

GO annotations are already relationally attached to canonical UUIDs in the metadata model. The unique key contains nullable `reference` and `qualifier`; PostgreSQL NULL uniqueness semantics mean this constraint may allow multiple rows with NULL values in those positions. Verify live data and insertion behavior before treating it as a strict natural-key deduplication guarantee.

## 4. Other metadata tables and ownership boundaries

- `dataset_runs`: primary key is `dataset_run_id`, not `id`; carries dataset name/type, source/version, status, and JSONB provenance.
- `jobs`: primary key `job_id`; optional FK `dataset_run_id`; job type/status/retry/idempotency metadata.
- `artifacts`: primary key `artifact_id`; unique URI; optional dataset/job FKs; size/checksum/source version.
- Migrations are the supported schema mutation path. Application startup does not use `metadata.create_all()`.
- PostgreSQL owns relational metadata; scientific files and Parquet outputs belong in object storage or their designated systems.

These tables provide run/artifact provenance but do not themselves define a new canonical protein identity.

## 5. PP-17 staging compatibility and source readiness

### 5.1 STRING crosswalk

The merged PP-17 implementation reads manifest-listed validated STRING crosswalk and rejected-interaction artifacts, verifies manifest/artifact integrity, and emits typed staging outputs with lineage columns:
- `source_manifest_uri`, `source_manifest_sha256`
- `source_artifact_uri`, `source_artifact_sha256`
- `source_version`, `source_schema_version`

The crosswalk parser retains `protein_id`, `uniprot_accession`, `string_ids`, `mapping_status`, `reason_code`, and `taxon_id` (plus serialized `alias_sources`). The mapped crosswalk records carry the existing canonical UUID as a string; unresolved rows must not be converted into canonical associations.

Latest bounded PP-17 integration evidence recorded for the sample cohort:
- Crosswalk staging rows: 10.
- Mapped: 3.
- Unresolved: 7.
- Quarantined: 0.
- Validated STRING interaction records: NOT_PUBLISHED.

**Decision:** STRING crosswalk is the only currently available PP-17 source input for an initial PP-18 bounded integration. It can contribute verified mapping associations for the 3 mapped records, subject to exact UUID existence and taxon/status reconciliation. The 7 unresolved records remain unresolved. Rejected interaction records are quality/rejection evidence, not PPI edges to integrate.

### 5.2 Other sources

The latest PP-17 quality summary explicitly reports:
- AlphaFold: blocked upstream — no AlphaFold artifact manifest.
- UniProt: blocked upstream — published UniProt object unavailable.
- GO: blocked upstream — no GO artifact manifest.
- STRING validated interactions: not published.

These are unavailable/unpublished states, not validated empty datasets. PP-18 must not bypass PP-16 manifests or read operational database tables as substitute Spark source inputs. Re-check these statuses at implementation time because upstream publication may change.

## 6. Join contract proposal grounded in current schema

1. Canonical entity key is the existing `proteins.protein_id` UUID only.
2. External identifiers remain namespaced by `source`, exact `source_id`, and `source_version`.
3. For relational mapping resolution, require a permitted status (`resolved` or `merged`) and a non-null FK to an existing canonical protein. Handle `deprecated` according to its explicit successor semantics; do not automatically treat it as an active mapping.
4. Validate `organism_id`/taxon compatibility wherever the source contract provides taxon information.
5. Keep one-to-many source observations in association/annotation outputs; do not multiply canonical protein entity rows.
6. Detect multiple source mappings to different canonical UUIDs, duplicate staging keys, and unexpected join fan-out. Fail closed when no documented rule resolves a conflict.
7. Preserve original source ID, namespace, release/version, mapping evidence/status, and PP-16/PP-17 lineage in every association or reconciliation output.
8. Missing manifest/artifact, published zero-row artifact, unresolved mapping, ambiguous mapping, and malformed/quarantined row are distinct outcomes.

## 7. Readiness matrix

| Source / record family | PP-16 validated artifact | PP-17 staging | PP-18 readiness |
|---|---|---|---|
| STRING crosswalk | Available | 10 rows; 3 mapped, 7 unresolved; 0 quarantined | Ready for bounded exact-UUID reconciliation |
| STRING validated interactions | Not published | Not staged | Blocked; belongs to PP-19 after publication |
| AlphaFold metadata/associations | Manifest unavailable | Blocked | Blocked |
| UniProt mappings | Published object unavailable | Blocked | Blocked |
| GO annotations | Manifest unavailable | Blocked | Blocked |

Re-run readiness before implementation. This matrix records the evidence available when this audit was authored.

## 8. Outstanding live Codespaces verification

The repository audit cannot establish the current database contents. Before implementing joins, run read-only queries in Codespaces and capture output in `data/reports/` (not `/tmp`). Verify:
- Current Alembic revision is `0002_pp15_go_annotations` or later.
- Actual table columns match the model/migrations.
- Cohort has 10 canonical protein UUIDs and expected existing UniProt mappings.
- Mapping counts by `source`, `source_version`, and `mapping_status`; identify duplicate canonical targets and taxon mismatches.
- Exact STRING crosswalk UUIDs exist in `proteins`; compare source taxon and mapped/unresolved status.
- Structure/chain association counts and duplicate source keys with NULL structure versions.
- GO annotation counts and potential duplicate natural keys where nullable key fields are NULL.
- Artifact rows and manifest/object existence for each upstream source.

Do not guess column names or assume an `id` column. Inspect `information_schema.columns` first or use the ORM models. All queries must be SELECT-only.

## 9. Audit conclusion and implementation gate

**Repository-level conclusion:** canonical identity ownership is already implemented by PP-12 in `proteins.protein_id`; external identity history is represented by `protein_id_mappings`; AlphaFold chain associations and GO annotations already reference canonical UUIDs. PP-18 should integrate staging into this existing identity model, not invent a new canonical entity or mapping registry.

**Implementation gate:** proceed with a STRING-crosswalk-only bounded proof after live Codespaces verification confirms the three mapped UUIDs exist and agree with current canonical records. Keep the other source families blocked until PP-16 validated artifacts are available and PP-17 successfully stages them. Do not alter schema or PP-14 policy as part of the audit.
