# PP-12B — Harden UniProt full bootstrap recovery, provenance, and concurrency

## 1. Objective

Harden the PP-12A UniProt reference-proteome bootstrap so a full UP000005640 / taxon 9606 import can be operated safely after explicit approval. Preserve stable project-owned protein UUIDs, make retry/recovery behavior deterministic, retain complete run/job/artifact lineage, and prevent concurrent imports from creating duplicate canonical proteins or mappings.

This task is code, migration, documentation, and test work. It does **not** authorize running `protein3d uniprot-bootstrap --all` or writing production PostgreSQL/MinIO data.

## 2. Evidence and current risks

The PP-12A review on 2026-12-10 established:

- The bootstrap fetches pages of up to 500 records and commits protein/mapping changes page by page. A later failure therefore leaves earlier pages committed.
- `_upsert_protein()` reuses existing resolved/merged mapping UUIDs and upserts a versioned mapping. The database enforces uniqueness on `(source, source_id, source_version)`.
- `proteins.canonical_accession` has a non-unique index only. Application-level duplicate detection does not prevent two concurrent workers from creating duplicate Protein rows.
- Every bootstrap invocation creates a new DatasetRun UUID and derives a Job idempotency key from that UUID. This does not by itself prevent overlapping invocations or identify a retry of an earlier logical import.
- Raw page uploads currently call `_upload_bytes()` with `dataset_run_id=None` and `job_id=None`. `_upsert_artifact()` persists those null values. The page object key is release/checksum based and may be reused by multiple runs; a single Artifact.dataset_run_id/job_id association may therefore be insufficient to represent shared-object lineage.
- The existing backup archives were listed successfully, but no isolated restore test has been completed.

## 3. Scope

### 3.1 Artifact provenance
- Trace raw page artifacts to the owning DatasetRun and Job.
- Decide and document how shared immutable page objects are represented across multiple runs: run-scoped object keys, a many-to-many artifact/run association, or another schema-compatible approach.
- Ensure retrying/upserting an artifact cannot silently erase valid provenance from a previous run.
- Keep object checksum, size, release, URI, and manifest references consistent.

### 3.2 Idempotency, resume, and concurrency
- Define distinct semantics for a new import, a retry of a failed logical import, and an intentionally new import.
- Prevent overlapping full imports for the same proteome/taxon/release or explicitly reject them with an actionable error.
- Preserve stable protein_id UUIDs across releases and retries.
- Reconcile page-level commits after interruption without duplicating proteins or mappings.
- Ensure failure status and partial-manifest behavior accurately describe committed progress.
- Do not claim exactly-once processing unless the implementation and tests demonstrate it.

### 3.3 Canonical identity integrity
- Audit existing duplicate and null canonical_accession values before adding a database uniqueness guarantee.
- Add a migration that enforces uniqueness for non-null canonical accessions, provided the audit establishes a safe migration path.
- Retain nullable canonical accessions for records whose identity is not yet resolved.
- Keep the existing unique mapping key (source, source_id, source_version) and conflict checks.
- Handle migration downgrade safely and document any irreversible/data-cleanup preconditions.

### 3.4 Tests and operator documentation
- Add unit and PostgreSQL integration tests for repeat runs, retry after failure following committed pages, UUID reuse across releases, duplicate canonical accession rejection, concurrent/overlapping bootstrap attempts, raw page artifact provenance across repeated runs, and DatasetRun/Job terminal status on success/failure.
- Update docs/ingestion/uniprot-bootstrap.md with supported retry/recovery procedure, concurrency behavior, and operator preflight.
- Keep the safe bounded default and explicit --all opt-in.

## 4. Out of scope
- Executing a full UniProt reference-proteome bootstrap.
- Any production PostgreSQL or MinIO mutation for cohort expansion.
- Running STRING crawling, PP-19 staging, graph/vector publication, or PP-20.
- Automatically deleting, merging, or rewriting existing Protein rows without an independently reviewed data-reconciliation plan.
- Changing the project's canonical protein UUID contract.

## 5. Implementation sequence
1. Add focused regression tests that reproduce the current artifact-lineage, retry, and concurrency risks.
2. Design the run/retry identity and shared-artifact lineage contract before changing persistence code.
3. Implement safe provenance and concurrency/idempotency behavior.
4. Audit canonical-accession duplicates and nulls; add the uniqueness migration only with a tested precondition and migration coverage.
5. Add interruption/retry and concurrent-run integration tests.
6. Update operator documentation and run the repository quality gates.
7. Produce a review report listing migrations, test results, unresolved risks, and explicit non-execution of the full bootstrap.

## 6. Acceptance criteria
- [ ] Raw page artifacts have queryable, correct lineage to the run/job(s) that consumed them; repeated runs do not erase prior lineage.
- [ ] New run, retry, and intentional re-import semantics are explicit, deterministic, and covered by tests.
- [ ] Concurrent full imports for the same logical cohort cannot create duplicate Protein rows or conflicting mapping rows.
- [ ] A failure after committed pages can be retried safely, with stable UUIDs and no duplicate mappings.
- [ ] Database uniqueness for non-null canonical accessions is enforced by a migration after a duplicate preflight; no silent destructive cleanup is performed.
- [ ] Success/failure state, partial manifest, and persisted progress remain mutually consistent.
- [ ] Unit and PostgreSQL integration tests cover all scenarios in Section 3.3/3.4.
- [ ] Ruff, mypy, and the relevant test suites pass.
- [ ] Operator documentation explains preflight, retry, and recovery without implying that a full import has been executed.
- [ ] No full bootstrap, production database write, or MinIO write is performed as part of this task.

## 7. Current status
- [x] PP-12A read-only implementation and database constraint review completed.
- [x] PP-12B branch created from project/Protein3D-PPI.
- [ ] Implementation and tests.
- [ ] Migration and duplicate preflight.
- [ ] Operator documentation and quality gates.
- [ ] Final review; full bootstrap remains separately gated.