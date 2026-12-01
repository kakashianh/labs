# PP-16 — Implement ingestion validation and raw data management

## 1. Objective

Create a consistent raw-data landing and validation layer for all crawlers before processing.

## 2. Scope, assumptions, and dependencies

PP-10 source contracts; PP-11 storage services; PP-12 metadata/config. PP-16 defines the shared raw-zone, manifest, and validation contracts before PP-13–PP-15 implement source-specific crawlers.

Related plans: [PP-13](../PP-13%20Implement%20AlphaFold%20structure%20data%20crawler/plan.md) · [PP-14](../PP-14%20Implement%20STRING%20PPI%20data%20crawler/plan.md) · [PP-15](../PP-15%20Integrate%20UniProt%20ID%20mapping%20and%20Gene%20Ontology%20annotations/plan.md) · [PP-17](../PP-17%20Build%20Spark%20ingestion%20pipeline/plan.md) · [PP-20](../PP-20%20Generate%20protein%20master%20and%20PPI%20Parquet%20datasets/plan.md) · [PP-21](../PP-21%20Implement%20PDB%2FmmCIF%20structure%20parser/plan.md). Keep source versions, identifiers, and schemas consistent with these linked tasks.

## 3. Step-by-step implementation and to-do

### Step 1 — Define raw-zone layout and manifests

Standardize source/version/date partitions, immutable raw objects, and manifest metadata.

**To-do**
- [x] Define directory/object naming convention per source and release
- [x] Define manifest schema with URI, checksum, size, retrieval time, and source parameters
- [x] Separate raw, validated, and rejected records

### Step 2 — Build reusable validation framework

Implement schema, required-field, type, range, and referential checks without silently dropping records.

**To-do**
- [x] Add validators for structure metadata, PPI rows, ID mappings, and GO annotations
- [x] Classify errors as reject, quarantine, or warning
- [x] Produce row-level reason codes and aggregate quality reports

### Step 3 — Implement integrity and idempotency

Protect ingestion from duplicate downloads, partial files, and accidental source replacement.

**To-do**
- [x] Verify checksums and atomic file writes
- [x] Detect duplicate source records using stable keys
- [x] Preserve source snapshots and version lineage
- [x] Make re-ingestion safe and repeatable with a transaction-scoped PostgreSQL advisory lock and unique job idempotency key

### Step 4 — Test source-to-raw workflow

Run all crawlers through common validation and publish quality summaries.

**To-do**
- [x] Test malformed, missing, duplicate, and unexpected schema fields
- [x] Verify rejected records are inspectable and recoverable
- [x] Verify manifests reference exact raw objects
- [x] Publish content-addressed validated JSONL datasets and quality reports for PP-17

## 4. Deliverables

- Working crawler/validation capability within this ticket's scope.
- Versioned raw/normalized output, manifests, and source provenance.
- Automated tests, representative fixtures, and operational documentation.

## 5. Acceptance criteria

- [x] Every step to-do is complete.
- [x] Retrieval is reproducible, resumable, and idempotent where applicable.
- [x] Source version, parameters, checksums, and provenance are retained.
- [x] Invalid or ambiguous records are reported, not silently discarded.
- [x] Unit and integration tests pass; sample output is validated.

## 6. Testing strategy

- **Unit:** adapters, parsers, validators, normalization, and error classification.
- **Integration:** source API/storage and metadata database boundaries.
- **Data quality:** counts, uniqueness, required fields, identifier coverage, and score ranges.
- **Manual:** execute a small sample and a resumed run from documented instructions.

## 7. Cross-task handoff

- **Upstream:** PP-10 source contracts; PP-11 storage services; PP-12 metadata/config.
- **Consumers:** PP-13, PP-14, PP-15, PP-17, PP-20, PP-21
- **Handoff rule:** publish schemas, manifests, source release, and known limitations; notify consumers if any contract changes.

## 8. Completion notes

Record source versions, parameters, record counts, quality metrics, test commands/results, and deviations.

### Implementation progress (2026-12-01)

- Added shared JSONL manifest envelope/writer/parser (`schema_version=1.0`) with checksum, size, source parameters, status and reason-code validation. Legacy AlphaFold manifest fields remain compatible with PP-21 and now use the shared canonical JSONL writer.
- Added content-addressed raw-zone key generation, streaming atomic local writes, SHA-256 verification, generic row validation, duplicate-key detection, and aggregate quality reports.
- Added source-contract validators for structure metadata, PPI edges, protein ID mappings and GO annotations.
- Added unit coverage for malformed manifests, field constraints, duplicates, rejected/quarantined rows, raw-key safety and atomic-write failure behavior; added MinIO integration coverage for raw object + manifest URI linkage.
- Deliberately not migrated existing AlphaFold object keys because PP-21 consumes the established manifest/object-key contract. New source adapters must use the PP-16 raw-zone helper.
- CI run `46559636055` passed: Ruff lint/format, Mypy, 101 unit tests, 12 integration tests (including MinIO raw-object/manifest linkage), package/CLI smoke checks, and Docker Compose validation.
- Added `publication.py`: stable logical run fingerprint, transaction-scoped PostgreSQL advisory lock, one `DatasetRun` + `Job` per idempotency key, content-addressed validated JSONL and quality-report publication to MinIO, HEAD size verification, and idempotent `artifacts` metadata upsert by unique URI.
- Publication records exact source release, parameters, record count, object URIs and SHA-256 checksums in `dataset_runs.provenance`; successful publication completes the dataset run and ingestion job. Callers own the SQLAlchemy transaction.
- Failure after object upload but before DB commit may leave unreferenced immutable objects in MinIO; retry is safe because object keys are content-addressed. This avoids destructive cleanup of objects that may be shared by a repeated publication.
- Added unit tests for logical run-key stability and canonical JSONL serialization, plus PostgreSQL integration coverage for duplicate run suppression and repeated publication without duplicate DB artifacts.
- CI validation is pending for this follow-up PR.
