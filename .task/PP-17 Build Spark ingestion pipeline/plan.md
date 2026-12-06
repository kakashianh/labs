# PP-17 — Build Spark ingestion pipeline

## 1. Objective

Build the first reproducible PySpark batch layer that discovers PP-16-published validated artifacts from source manifests, reads them with explicit schemas, and emits typed staging datasets with lineage and quality summaries.

PP-17 is an orchestration and read/validate boundary. It must not absorb the business transformations owned by PP-18 (canonical integration), PP-19 (PPI cleaning), or PP-20 (final master/Parquet publication).

## 2. Scope and dependencies

### Upstream contracts

- PP-10: shared architecture, ownership boundaries, and data contracts.
- PP-11: local runtime and storage services.
- PP-12: application configuration and metadata database.
- PP-13: AlphaFold source artifacts and manifests.
- PP-14: STRING source artifacts and source-specific quality report.
- PP-15: UniProt mappings and GO annotations.
- PP-16: validated JSONL publication, immutable artifact URIs, checksums, provenance, and idempotent metadata publication.

### In scope

1. Spark runtime compatibility and local execution contract.
2. Manifest-driven artifact discovery; never scan arbitrary MinIO prefixes or infer object keys.
3. Schema-first readers for AlphaFold metadata, UniProt mappings, GO annotations, and STRING interaction records when a validated artifact is published.
4. Typed staging outputs, source lineage, deterministic run parameters, and stage-level quality summaries.
5. A bounded sample run and repeat-run verification.

### Explicitly out of scope

- Re-crawling AlphaFold, STRING, or UniProt.
- Re-opening PP-14 Ensembl/UniProt identity research or changing its allowlist/policy.
- Relaxing identifier matching, inferring mappings from gene symbols, or sequence-similarity fallback.
- Canonical cross-source joins and UUID integration (PP-18).
- PPI filtering, endpoint resolution, deduplication, and graph-ready edge generation (PP-19).
- Final protein master/PPI Parquet publication (PP-20).
- JanusGraph loading, embeddings, or model training.

## 3. Implementation strategy

### Step 0 — Source readiness inventory (read-only)

Before writing readers, inspect the actual PP-16 artifact metadata and manifests for the current sample cohort. Record source, release, manifest URI, validated artifact URI, schema version, checksum, row count, and publication status.

**To-do**
- [ ] Inspect current PP-13 AlphaFold published artifacts.
- [ ] Inspect PP-15 UniProt mapping and GO annotation artifacts.
- [ ] Inspect PP-14 STRING run bf341273-ba02-49a4-bd0d-546b4e3ab3cb and its quality report.
- [ ] Distinguish a valid empty dataset from a missing/unpublished validated artifact; do not treat validated_uri=None as an empty file.
- [ ] Produce a source-readiness matrix and record any blocked reader without changing upstream data.

**Gate:** PP-17 may implement readers for sources with a PP-16 validated artifact and known schema. A source without one remains explicitly blocked; do not repair it by bypassing PP-16.

### Step 1 — Pin Spark runtime and job interface

Confirm compatible Java, PySpark, and Python versions against the repository's locked Python 3.13 environment before pinning dependencies. Keep local execution reproducible in Codespaces and CI.

**To-do**
- [ ] Verify and document the supported Java/PySpark/Python matrix.
- [ ] Pin the compatible PySpark dependency and required Java runtime assumptions.
- [ ] Define a CLI/job interface accepting source name, manifest URI or manifest reference, source run ID, output location, and deterministic run parameters.
- [ ] Reuse existing application settings for MinIO/PostgreSQL; do not introduce parallel credentials or endpoints.
- [ ] Emit structured logs with run ID, source version, input/output counts, duration, and failure reason.

### Step 2 — Implement manifest-driven artifact discovery

Use PP-16 manifests and artifact metadata as the only authority for input objects. Verify checksum and size before Spark reads an artifact. Keep object URIs and source lineage attached to every stage.

**To-do**
- [ ] Read manifest and artifact metadata through existing PP-16 contracts.
- [ ] Resolve only manifest-listed validated artifacts.
- [ ] Verify object existence, byte size, and SHA-256 using existing integrity helpers.
- [ ] Reject unsupported manifest/schema versions with actionable errors.
- [ ] Never glob/list a raw-zone prefix to discover input files.

### Step 3 — Implement schema-first Spark readers

Build one reader per available validated source. Explicitly define types and nullability; do not rely on schema inference.

**To-do**
- [ ] Add AlphaFold metadata reader.
- [ ] Add UniProt mapping reader.
- [ ] Add GO annotation reader, preserving evidence code and source references.
- [ ] Add STRING interaction reader when the source-readiness gate confirms a validated artifact.
- [ ] Preserve source identifiers, source release, source run ID, artifact URI, checksum, and schema version.
- [ ] Keep malformed rows visible through reason-coded quarantine/quality output; do not silently drop them.
- [ ] Handle zero-row input only when the manifest explicitly certifies a published, validated zero-row artifact.

### Step 4 — Orchestrate typed staging outputs

Create a small composable pipeline that reads one source snapshot at a time and writes deterministic typed staging outputs. Do not perform PP-18/PP-19 business joins or filtering here.

**To-do**
- [ ] Define stable staging schemas and version them.
- [ ] Implement source-level stages with explicit input/output contracts.
- [ ] Persist outputs through existing storage/publication helpers where compatible; avoid a second publication mechanism.
- [ ] Record input manifest references, checksums, parameters, code/schema version, counts, and output checksums.
- [ ] Make a repeated run over the same immutable inputs/configuration idempotent.
- [ ] Fail closed on changed checksums, incompatible schemas, or incomplete manifests.

### Step 5 — Test bounded sample and operational behavior

Use the existing human cohort (taxon_id=9606, UP000005640, sample limit 10) and small fixtures. Do not expand to the full proteome in this task.

**To-do**
- [ ] Unit-test schema parsing, type conversion, malformed records, nulls, and empty datasets.
- [ ] Test manifest-only discovery and checksum/size mismatch rejection.
- [ ] Test source lineage propagation into staging outputs.
- [ ] Test deterministic output and repeat-run idempotency.
- [ ] Add integration tests for MinIO artifact reads and local Spark execution.
- [ ] Capture row counts and quality metrics per source; explain differences from manifest counts.
- [ ] Inspect Spark plans, partition counts, and memory behavior; avoid unnecessary collect() and driver-side materialization.

## 4. Deliverables

- Reproducible local Spark runtime and documented compatibility matrix.
- Manifest-driven readers for every source that passes the readiness gate.
- Versioned typed staging schemas and deterministic staging outputs.
- Automated unit/integration/data-regression tests.
- A source-readiness matrix, sample run report, quality summary, and PP-18/PP-19 handoff notes.

## 5. Acceptance criteria

- [ ] Spark and Java compatibility is verified against the locked project Python environment and documented.
- [ ] Readers consume only validated artifact URIs referenced by PP-16 manifests.
- [ ] Every consumed artifact passes checksum and size verification before parsing.
- [ ] Explicit schemas are used; schema inference is not used for production readers.
- [ ] Source identifiers and complete lineage survive into staging outputs.
- [ ] Malformed records are quarantined/reported with reason codes, not silently discarded.
- [ ] A valid empty dataset is distinguishable from a missing or unpublished artifact.
- [ ] The bounded cohort run is reproducible and repeat-run behavior is idempotent.
- [ ] CI passes unit, integration, lint, type-check, and CLI smoke tests.
- [ ] No PP-14 identity policy, allowlist, or crawl behavior is changed by PP-17.

## 6. Testing strategy

- **Unit:** manifest resolution, schema parsing, type conversion, malformed/null/empty input behavior, lineage, and deterministic transforms.
- **Integration:** local Spark + MinIO validated artifact read, checksum rejection, and staging publication.
- **Data regression:** source-to-staging row counts, unique keys where guaranteed by source contracts, nullability, and source/run lineage.
- **Operational:** same-input rerun, interrupted/failed read behavior, and bounded resource profile.

## 7. Cross-task handoff

- **PP-18:** typed source staging datasets plus explicit mapping fields, source identifiers, and lineage; PP-18 owns canonical cross-source integration.
- **PP-19:** raw STRING interaction staging records and preserved confidence/evidence fields; PP-19 owns endpoint resolution and PPI cleaning.
- **PP-20:** stable versioned schemas and reproducible staging snapshots; PP-20 owns final protein master and PPI Parquet datasets.
- **Handoff rule:** publish schema version, manifest/run references, source release, row counts, quality report, output URI/checksum, and known limitations. Do not create competing definitions for shared IDs or scores.

## 8. Completion notes

Record runtime versions, exact command/configuration, source manifest and artifact URIs, checksums, per-stage counts, quality metrics, output locations, test results, and any source blocked by the readiness gate.
