# PP-12A — Bootstrap human protein cohort from UniProt Reference Proteome

## 1. Objective

Populate the PP-12 PostgreSQL protein identity registry with a reproducible initial Homo sapiens reference-proteome cohort and resolved UniProt accession mappings. This establishes the prerequisite data required by PP-13 AlphaFold discovery and provides the canonical identity anchor for downstream STRING mapping, integration, and master-dataset generation.

This is a one-time/bootstrap-capable source-ingestion task, not a replacement for PP-15 identifier resolution or PP-18 dataset normalization.

## 2. Scope, assumptions, and dependencies

### Dependencies
- **PP-10:** canonical protein contracts and opaque internal identity semantics.
- **PP-11:** local PostgreSQL service through Docker Compose.
- **PP-12:** existing PostgreSQL models/migrations, dataset-run lifecycle, typed configuration, and repositories.
- **PP-16:** shared raw-zone, manifest, and validation conventions.
- **UniProt:** official Reference Proteome data for Homo sapiens, taxonomy ID `9606`; default proteome accession `UP000005640` must be configurable and recorded as provenance.

### Ownership and identity rules
- Create project-owned `proteins.id` UUIDs; never derive UUIDs from UniProt accessions.
- Store each UniProt accession as an external mapping in `protein_id_mappings` with source `uniprot` and status `resolved`.
- Use existing PP-12 models and constraints. No schema migration is expected; if required fields or uniqueness semantics are missing, stop and propose a separate schema task.
- Keep the UniProt accession as an external key, not the primary key or foreign key.
- Scope the initial cohort to the configured organism/proteome; default taxonomy is `9606`.
- Do not fetch AlphaFold structures, STRING interactions, GO annotations, or build Parquet datasets in this task.
- Do not delete proteins or mappings during refresh when an upstream release changes. Mark/record source snapshot and report additions, unchanged records, and records absent from the new snapshot; destructive reconciliation requires an explicit policy.

## 3. Step-by-step implementation and to-do

### Step 1 — Define the UniProt Reference Proteome source contract

Select the official UniProt Reference Proteome export/API and pin the exact source identifier, retrieval timestamp, release/version when exposed, fields, and checksum.

**To-do**
- [x] Confirm the official source endpoint/export format and current field names.
- [x] Configure proteome accession (default `UP000005640`), taxonomy ID (default `9606`), timeout, retry/backoff, and batch size.
- [x] Define the minimum fields required to create a protein record and resolved UniProt mapping.
- [x] Define handling for missing accessions, duplicate accessions, isoform accessions, obsolete/deleted entries, and records with conflicting organism metadata.
- [x] Preserve the raw source file or source response and a manifest/checksum in the project's configured raw-data storage convention; do not commit a full proteome dump.

### Step 2 — Parse and validate the cohort

Build a typed parser and validate the source snapshot before writing database rows.

**To-do**
- [x] Parse stable UniProt accession, organism/taxonomy, recommended protein name, gene names, sequence length, and sequence only when supported by the existing PP-12 model/metadata contract.
- [x] Reject or quarantine records whose accession is absent/invalid or whose organism conflicts with the configured taxonomy.
- [x] Deduplicate by canonical UniProt accession using a documented deterministic rule; record isoform accessions as explicit manifest rejections rather than silently collapsing them.
- [x] Produce counts for source rows, valid canonical accessions, duplicates, invalid rows, and out-of-taxonomy rows.
- [x] Validate each bounded API page completely before writing that page's protein/mapping batch; malformed or conflicting duplicate records fail the run.

### Step 3 — Upsert canonical protein identities and mappings

Use PP-12 repositories/models and existing transaction boundaries to create the initial cohort.

**To-do**
- [x] For each valid canonical accession, find an existing resolved `uniprot` mapping and reuse its `protein_id` when present.
- [x] Otherwise create a new opaque protein UUID and the associated resolved UniProt mapping in one transaction.
- [x] Populate only fields supported by the existing `proteins` model; preserve additional source attributes in the existing provenance/JSON metadata field where available.
- [x] Record source version, proteome accession, taxonomy, source identifier, and retrieval provenance.
- [x] Use database uniqueness constraints and conflict-safe upserts; never create duplicate protein identities on rerun.
- [x] Do not overwrite richer non-null canonical metadata with empty or lower-quality source values.
- [x] Do not create resolved mappings for ambiguous, invalid, or unverified accessions.

### Step 4 — Track dataset run and resumability

Represent bootstrap execution using the PP-12 dataset-run lifecycle.

**To-do**
- [x] Create a dataset run with a stable dataset name such as `uniprot_reference_proteome`, source/version, parameters, and provenance.
- [x] Record status transitions and final counts for inserted, updated, unchanged, rejected, and failed records.
- [x] Ensure database writes are batched but transactionally safe; a failed batch must not mark the overall run completed.
- [x] Make repeated execution against the same source snapshot idempotent.
- [x] Support restart/resume without duplicate identities or mappings.
- [x] Keep source-snapshot identity and run identity distinct.

### Step 5 — Test and validate the populated registry

**To-do**
- [x] Unit-test parsing, taxonomy validation, accession normalization, duplicate handling, isoform policy, and provenance serialization.
- [x] Add PostgreSQL Testcontainers integration tests using the actual PP-12 Alembic migrations.
- [x] Verify every seeded protein has exactly the expected resolved UniProt mapping under the schema's uniqueness rules.
- [x] Verify repeated import of the same fixture produces no duplicate proteins or mappings.
- [x] Verify failed/partial imports are not marked completed and can be resumed safely.
- [x] Test that an existing protein UUID is reused when its resolved UniProt mapping already exists.
- [x] Defer the live sample against the user's private PP-11 Compose PostgreSQL/MinIO runtime until the user can run it; the reason and bounded command are documented, and no live run is claimed.

### Step 6 — Publish the bootstrap contract for downstream tasks

**To-do**
- [x] Document CLI invocation, configuration, source attribution, rate limits, refresh behavior, and troubleshooting.
- [x] Publish the cohort manifest/schema with internal `protein_id`, external UniProt accession, taxonomy, source version, and import outcome.
- [x] Document the readiness query used by PP-13: human proteins joined to resolved `source='uniprot'` mappings.
- [x] Define a clear preflight failure when the eligible cohort is empty; downstream crawlers must not report a successful no-op when bootstrap was not run.
- [x] Record known limitations and handoff notes for PP-13, PP-14, PP-15, PP-16, and PP-18.

## 4. Deliverables

- UniProt Reference Proteome downloader/reader and typed parser.
- Idempotent PostgreSQL bootstrap/upsert flow using existing PP-12 schema.
- Dataset-run provenance and machine-readable cohort manifest.
- Unit and PostgreSQL integration tests, plus documented live-sample result or explicit deferral.
- Operational documentation and downstream readiness contract.

## 5. Acceptance criteria

- [x] A configured human reference-proteome sample populates `proteins` and `protein_id_mappings`.
- [x] Every imported canonical accession is represented by an opaque internal UUID and a resolved UniProt mapping.
- [x] Existing UUIDs are reused; reruns do not duplicate logical proteins or mappings.
- [x] Organism/taxonomy, accession validity, duplicate, and isoform policies are explicit and tested.
- [x] Dataset run provenance records source/proteome version, parameters, counts, and outcome.
- [x] Partial failures remain visible and resumable; failed imports are never marked completed.
- [x] Existing PP-12 schema is reused without unplanned migration.
- [x] PP-13 can select eligible proteins using the documented join and fails preflight if the cohort is unexpectedly empty.
- [x] Unit tests and PostgreSQL integration tests pass.
- [x] A live sample is explicitly deferred until the user's private Compose runtime is available; no live result is claimed.

## 6. Testing strategy

- **Unit:** source parsing, accession validation, taxonomy filtering, duplicate/isoform policy, upsert decisions, and manifest generation.
- **PostgreSQL integration:** Testcontainers with PP-12 migrations, uniqueness, transactions, idempotency, rollback, and dataset-run lifecycle.
- **Live sample:** small bounded request to the official UniProt source; record release/version, retrieval date, sample size, and checksum where available.
- **Quality gates:** Ruff, Mypy, pytest, migration checks, and CLI smoke tests.

## 7. Cross-task handoff

- **Upstream:** PP-10 identity contracts; PP-11 PostgreSQL runtime; PP-12 metadata schema/configuration.
- **Consumers:** PP-13 AlphaFold cohort selection; PP-14 STRING cohort/identity reference; PP-15 external ID mapping and GO annotations; PP-16 raw-data validation; PP-18 canonical integration.
- **Handoff rule:** downstream tasks consume the existing internal UUID and UniProt mapping. They must not create a parallel protein registry or reinterpret UniProt accession as an internal ID.

## 8. Completion notes

Implementation on `feat/pp-12a-uniprot-cohort-bootstrap`:
- Added a paginated UniProtKB REST client using `proteome:{UPID}`, JSON fields, `Link rel="next"`, `X-UniProt-Release`, and `X-UniProt-Release-Date`.
- Added a safe CLI default of 10 entries; full proteome import requires explicit `--all`.
- Added canonical accession/taxonomy/sequence validation, deterministic deduplication, and explicit isoform rejection outcomes.
- Added UUID-preserving, release-versioned mapping upserts and page-batched PostgreSQL transactions using the existing PP-12 schema.
- Added raw API page and per-run manifest uploads to MinIO with SHA-256, size, HEAD, and readback verification; partial manifests are retained for failed runs, and artifact metadata uses the existing PP-12 `artifacts` table.
- Added unit coverage and PostgreSQL Testcontainers integration coverage for repeat-run idempotency, UUID reuse across releases, sequence refresh, out-of-taxonomy rejection, and partial-failure resume.
- Added `protein3d uniprot-bootstrap`, environment settings, operator documentation, and PP-13 empty-cohort preflight failure.
- No schema migration or new runtime dependency was added.

Validation completed in [GitHub Actions run 46154026631](https://github.com/kakashianh/labs/actions/runs/46154026631): Ruff lint, Ruff format, Mypy, unit tests, PostgreSQL Testcontainers integration tests (including same-release idempotency, cross-release UUID reuse, partial-failure manifest persistence/resume, and taxonomy rejection), CLI smoke checks, and Docker Compose validation all passed. A live sample against the user's private PP-11 Compose PostgreSQL/MinIO runtime remains deferred until the user runs the documented bounded command; it is not claimed as passed.

Record UniProt source endpoint/export, proteome accession, release/version, retrieval date, source checksum, taxonomy/sample parameters, inserted/updated/unchanged/rejected/failed counts, test commands/results, live sample outcome, and deviations.
