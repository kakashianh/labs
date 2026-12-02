# PP-14 — Implement STRING PPI data crawler

## 1. Objective

Acquire a reproducible, versioned human protein-protein interaction (PPI) dataset from STRING, anchored to the project's existing PP-12A canonical protein cohort. Preserve source identifiers, confidence scores, evidence-channel scores, raw responses, and retrieval provenance so downstream PP-17/PP-19 processing can reproduce filtering and graph construction.

PP-14 owns STRING source acquisition and source-specific validation. It does not create a second protein registry, implement general-purpose external identifier resolution owned by PP-15, build Spark transformations owned by PP-17, or create JanusGraph schema/graph operations owned by PP-26/PP-27.

## 2. Scope, assumptions, and dependencies

### 2.1 Dependencies

- **PP-10:** canonical protein identity and PPI data contracts.
- **PP-11:** PostgreSQL and MinIO runtime.
- **PP-12:** opaque internal protein UUIDs, external identifier mappings, dataset runs, artifact metadata, typed configuration, and storage URI conventions.
- **PP-12A:** canonical human protein cohort and resolved UniProt accession mappings.
- **PP-16:** shared raw-zone, manifest, validation, quarantine, and idempotency conventions. Confirm the implemented contract before coding; do not invent a competing manifest or raw-zone format.
- **STRING:** pinned release and documented API/download format.

Related plans: [PP-12](../PP-12%20Design%20metadata%20database%20schema%20and%20application%20configuration/plan.md) · [PP-12A](../PP-12A%20Bootstrap%20human%20protein%20cohort%20from%20UniProt%20Reference%20Proteome/plan.md) · [PP-15](../PP-15%20Integrate%20UniProt%20ID%20mapping%20and%20Gene%20Ontology%20annotations/plan.md) · [PP-16](../PP-16%20Implement%20ingestion%20validation%20and%20raw%20data%20management/plan.md) · [PP-17](../PP-17%20Build%20Spark%20ingestion%20pipeline/plan.md) · [PP-19](../PP-19%20Clean%20and%20filter%20protein%20interaction%20datasets/plan.md) · [PP-26](../PP-26%20Design%20JanusGraph%20protein%20interaction%20schema/plan.md).

### 2.2 Ownership and identity rules

- The cohort is sourced from PP-12A using resolved `source='uniprot'` mappings for Homo sapiens, taxonomy ID `9606`.
- `protein_id` remains the project's opaque UUID. UniProt accessions and STRING protein IDs are external identifiers, never internal primary keys.
- Do not create protein records merely because STRING returns an endpoint outside the selected cohort.
- Preserve both original STRING endpoint IDs and the UniProt accession used to resolve each cohort member.
- Produce a deterministic STRING-ID-to-cohort crosswalk as a versioned artifact. Reuse PP-12 mapping/repository contracts where appropriate; coordinate any persistent `protein_id_mappings` writes with PP-15 to avoid duplicate mapping ownership.
- The normalized PP-14 handoff uses internal `protein_id_a` / `protein_id_b` UUIDs plus source STRING IDs. It must not replace or mutate canonical protein identity.
- Default graph scope is the **induced subgraph** over the selected PP-12A cohort: retain an interaction only when both endpoints resolve unambiguously to members of that cohort. Preserve out-of-cohort and unresolved observations in raw/quality outputs with reason codes; do not silently discard them.

### 2.3 Source and retrieval policy

- Organism: Homo sapiens, taxonomy ID `9606`.
- STRING release: required, explicitly pinned per run; never resolve an unpinned `latest` release silently.
- API version / bulk-file schema: record the exact version and endpoint or download resource used.
- Initial combined confidence threshold: `700` on STRING's native `0–1000` scale; configurable per run.
- Preserve native scores as integers. If a normalized `0–1` value is useful downstream, store it in a separate derived field and never overwrite the source score.
- Prefer STRING detailed interaction data when available so evidence-channel scores are retained. If the selected endpoint/resource does not expose a channel, record it as unavailable/null rather than synthesizing it.
- Before implementation, compare the official STRING API and versioned bulk-download option for the human cohort size. Select and document the retrieval method that can cover cross-batch interactions without omissions. Do not naively query disjoint chunks with a within-chunk network endpoint if that would miss edges between chunks.
- Configure caller identity/user-agent, request timeout, bounded retry/backoff, batch size, concurrency, and rate-limit behavior. Do not hardcode credentials or unbounded retries.

## 3. Step-by-step implementation and to-do

### Step 1 — Define STRING source, query, and confidence contracts

Pin the source release and document the source schema and retrieval semantics before writing the crawler.

**To-do**
- [x] Pin STRING release `12.5`, human organism-filtered bulk resources `9606.protein.aliases.v12.5.txt.gz` and `9606.protein.links.detailed.v12.5.txt.gz`; record the source URL and normalized schema version.
- [x] Use the complete organism-filtered detailed-links bulk file rather than cohort-chunked network API calls; filtering the full human source file preserves cross-partition interactions.
- [x] Configure taxonomy `9606`, explicit release, native threshold default `700`, request timeout, bounded exponential retries, `Retry-After`, HTTP Range resume, and a project User-Agent.
- [x] Select only proteins with `organism_id=9606`, canonical accession, and a resolved exact UniProt mapping; fail preflight for an empty cohort.
- [x] Define exact UniProt_AC/UniProt_ID alias matching; no alias is unresolved, multiple STRING IDs or shared STRING IDs are ambiguous, and only one-to-one mappings are admitted.
- [x] Parse combined, neighborhood, fusion, cooccurrence, coexpression, experimental, database, and textmining scores as native integers `0–1000`.
- [x] Add compact gzip TSV fixtures covering the STRING aliases and detailed-links schemas; no full source dump is committed.

### Step 2 — Implement cohort mapping and interaction retrieval

Implement a source adapter with deterministic batching, complete edge coverage, and resumable execution.

**To-do**
- [x] Load the PP-12A cohort from PP-12 `proteins` and resolved `protein_id_mappings`; retain UUID, accession, taxonomy, and deterministic cohort digest.
- [x] Resolve exact accessions from the pinned STRING protein aliases bulk resource.
- [x] Publish a release-versioned crosswalk artifact with STRING alias source, candidate IDs, mapped/unresolved/ambiguous status, and stable reason codes.
- [x] Reuse existing internal UUIDs and publish the crosswalk only; PP-14 does not create proteins or write competing `protein_id_mappings`.
- [x] Download the complete pinned organism-specific detailed-links resource; the bulk resource is the complete interaction universe, so no request partitioning is required.
- [x] Full-file filtering avoids cross-batch omissions; canonical undirected edge keys deduplicate AB/BA observations and count conflicts.
- [x] Store exact compressed aliases and detailed-links source files in the PP-16 raw zone before parsing.
- [x] Handle retryable HTTP/network failures, HTTP 429 `Retry-After`, permanent HTTP failures, size limits, and bounded retry count.
- [x] Persist each raw resource's completed status, object key/URI, checksum, size, URL, attempt count, and completion time in `dataset_runs.provenance`; retry restores missing local files from MinIO before redownloading.
- [ ] Record partial failures and allow the run to remain incomplete/failed until all required partitions have been processed.

### Step 3 — Normalize and persist raw, validated, and rejected data

Use PP-16 conventions and PP-12 artifact metadata. Keep raw source observations immutable.

**To-do**
- [x] Store raw STRING source files under the shared `raw/string/version=12.5/date=...` content-addressed layout and link artifacts to the dataset run.
- [x] Generate the PP-16 JSONL manifest with source/release, resource URL, taxonomy, parameters, retrieval time, URI, size, SHA-256, and artifact status.
- [x] Preserve both STRING IDs, source-file checksum, canonical source edge key, combined score, and all seven available evidence channels in normalized edges.
- [x] Publish normalized records with the required fields, UniProt accessions, schema version, source file checksum, and dataset-run UUID.
- [x] Canonicalize normalized endpoints and stable edge key; immutable raw compressed source preserves original row ordering.
- [x] Preserve the complete raw source files independently from the deduplicated normalized induced-subgraph output.
- [x] Publish raw source artifacts, validated crosswalk/interactions, and rejected interactions with stable reason codes under PP-16 manifest conventions.
- [x] Use release/date/content-addressed keys, atomic local raw writes for downloads, MinIO HEAD plus GET checksum verification, and manifest publication after verification.
- [x] Register artifacts against existing `artifacts`, `dataset_runs`, and `jobs`; no PPI edge table or migration added.
- [x] Use PP-16 logical idempotency keys; release, threshold, and cohort snapshot digest define distinct runs, while raw keys are content-addressed.

### Step 4 — Validate quality and publish the downstream handoff

Validate source integrity, cohort membership, scores, mapping coverage, and output reproducibility before PP-17/PP-19 consume the dataset.

**To-do**
- [x] Validate human taxon, required STRING IDs, unique one-to-one mapping cardinality, integer score fields, and native `0–1000` range.
- [x] Count and quarantine self-loops, duplicate/reversed observations, conflicting duplicates, unresolved/ambiguous crosswalk rows, and out-of-cohort endpoints; malformed detailed rows fail the source parse.
- [x] Apply configurable native threshold default `700` only to normalized output; below-threshold rows remain in raw source and quality counts.
- [x] Publish source, unique, accepted, below-threshold, self-loop, duplicate/conflicting duplicate, out-of-cohort, and mapping-status counts.
- [x] Publish native confidence bands and mapped/eligible cohort coverage in the quality report.
- [x] Derive normalized UUID endpoints exclusively from the PP-12A cohort query; no protein rows are created.
- [x] Reuse PP-12's resolved UniProt mapping contract and exact STRING alias policy; PP-14 publishes a crosswalk without competing persistent mapping writes.
- [x] Automated tests cover deterministic edge keys, HTTP Range resume, disk-backed edge deduplication, and a PostgreSQL interrupted-run retry that restores the first raw resource from an S3-compatible store and proves same-run idempotency. A live real-MinIO/STRING run remains required.
- [x] Publish normalized schema version, manifest, release/parameters, quality report, known limitations, and CLI bounded-sample support.
- [ ] Document the handoff contract for PP-26/PP-27 without implementing graph schema or graph writes in PP-14.

## 4. Deliverables

- Version-pinned STRING API/bulk source adapter for human PPI retrieval.
- Reproducible PP-12A cohort-to-STRING identifier crosswalk.
- Immutable raw source artifacts, validated normalized interaction dataset, rejected/quarantined records, and manifests following PP-16 conventions.
- Source provenance including release, API/schema version, parameters, checksums, retrieval times, and dataset-run linkage.
- Quality report with confidence distribution, mapping coverage, duplicate/self-loop/rejection counts, and known limitations.
- Unit/integration tests, representative fixtures, bounded live sample, and operational documentation.
- Published normalized schema and handoff notes for PP-15, PP-16, PP-17, PP-19, and PP-26/PP-27.

## 5. Acceptance criteria

- [ ] STRING release and API/bulk schema version are explicitly pinned and reproducible.
- [ ] Organism is restricted to taxonomy `9606`; the selected PP-12A cohort is recorded as an input snapshot.
- [ ] Every normalized endpoint resolves unambiguously to an existing PP-12 internal protein UUID; unresolved, ambiguous, and out-of-cohort observations remain inspectable with reason codes.
- [ ] Original STRING IDs and UniProt accessions are retained for both endpoints.
- [ ] Combined score and all available evidence-channel scores are preserved on the native `0–1000` scale.
- [ ] Confidence threshold is configurable and defaults to `700`; filtering does not destroy below-threshold raw observations.
- [ ] Retrieval strategy demonstrably avoids missing interactions across request partitions/batches.
- [ ] Raw, validated, and rejected outputs conform to PP-16 conventions and are referenced by checksum-verified manifests.
- [ ] Retrieval is bounded, resumable, and idempotent for the same source release and parameter set.
- [ ] Re-ingestion with a different release/parameter set preserves prior source snapshots and lineage.
- [ ] Invalid, duplicate, self-loop, ambiguous, and out-of-cohort records are counted and reported rather than silently discarded.
- [ ] No duplicate protein registry or new relational PPI-edge table is introduced by PP-14.
- [ ] Unit tests, integration tests, data-quality checks, CLI smoke tests, and a bounded live STRING sample pass.
- [ ] Downstream schema, manifest, source version, quality report, and known limitations are published for PP-17/PP-19.

## 6. Testing strategy

- **Unit:** source response parsing, schema/version adapters, score parsing/range validation, endpoint normalization, undirected edge keys, duplicate/self-loop detection, mapping cardinality, and reason-code classification.
- **Integration:** STRING adapter against recorded fixtures; PP-12A cohort query against PostgreSQL Testcontainers; MinIO raw/manifest write, checksum, readback, and atomic publication; dataset-run/artifact lifecycle.
- **Resumability/idempotency:** same snapshot rerun, interrupted batch resume, repeated/overlapping batch results, changed release/parameters, and partial failure not marked completed.
- **Data quality:** taxonomy, cohort coverage, endpoint resolution, score distribution, confidence bands, duplicates, self-loops, rejected records, and source-to-normalized count reconciliation.
- **Live sample:** small bounded request/download against the pinned STRING release; record retrieval date, release, parameters, record counts, checksum, and any rate-limit behavior. Do not run an unbounded full-human crawl as the first live test.
- **CI:** Ruff, Mypy, unit tests, PostgreSQL/MinIO integration tests where supported, CLI smoke checks, and Docker Compose configuration validation. Clearly distinguish CI service validation from a live external STRING request.

## 7. Cross-task handoff

- **Upstream:** PP-10 identity/PPI contracts; PP-11 infrastructure; PP-12 metadata/config/artifact contracts; PP-12A human cohort; PP-16 shared raw-zone and validation conventions.
- **PP-15:** coordinate STRING external-ID mapping ownership and shared mapping utilities; PP-14 publishes its STRING crosswalk and does not create a competing resolver.
- **PP-17:** consumes versioned raw/validated artifacts and manifests; owns Spark-scale ingestion/transformation.
- **PP-19:** consumes normalized interactions and preserved source scores/evidence; owns downstream cleaning/filtering policy beyond PP-14's source-level validation.
- **PP-26/PP-27:** consume stable endpoint UUIDs and PPI edge attributes; own JanusGraph schema and graph persistence.
- **Handoff rule:** publish source release, API/schema version, cohort snapshot, normalized schema, manifest, checksums, quality metrics, rejected-record reason codes, and known limitations. Any shared contract change must be coordinated with its owning plan and affected consumers.

## 8. Implementation notes (PR in progress)

- Source release pinned to STRING `12.5`; resources are the organism-filtered aliases and detailed-links bulk files for taxonomy `9606`.
- Full-file bulk retrieval is chosen because the human organism-filtered detailed file is approximately 98.2 MB and contains the complete human interaction set; filtering this file against the cohort avoids API chunk-boundary omissions. The official download page describes detailed links as including evidence-channel subscores and states scores are multiplied by 1000.
- Current implementation includes the pinned source adapter, exact alias crosswalk, normalized induced-subgraph writer, disk-backed SQLite edge deduplication for full-cohort memory bounds, PP-16 raw/manifest integration, MinIO readback verification, quality report, CLI, and fixture/PostgreSQL cohort tests.
- Remaining before PP-14 completion: PostgreSQL resource-level checkpoint lifecycle, live bounded STRING sample, full MinIO/DB idempotency/resume integration test, and final handoff documentation after live validation.

## 9. Completion notes

Record:
- STRING release, API version or bulk resource/schema, endpoint, and retrieval date.
- Organism/taxonomy, cohort snapshot/run ID, confidence threshold, batch/partition strategy, and all request parameters.
- Eligible cohort size, mapped/unmapped/ambiguous protein counts, raw rows, unique interactions, confidence distribution, duplicates, self-loops, out-of-cohort and rejected counts.
- Raw/validated/rejected artifact URIs, manifest URI, checksum algorithm/values, and dataset-run ID.
- Test commands/results, bounded live sample outcome, retry/resume/idempotency results, and deviations.
- Cross-task handoff confirmation with PP-15, PP-16, PP-17, PP-19, and PP-26/PP-27.

## 10. Live acceptance reconciliation — 2026-12-01 (blocked by UniProt upstream)

A real-infrastructure acceptance attempt was performed on 2026-12-01 against PostgreSQL 17.6 and MinIO. PostgreSQL connectivity, MinIO bucket/object access, UniProt REST search, and STRING static-resource HEAD checks were healthy. Migration `0002_pp15_go_annotations` applied successfully; `go_annotations` exists and contains zero rows.

The PP-15 prerequisite command `uv run protein3d uniprot-resolve --sample-limit 10` did not complete. UniProt ID Mapping job `nkDjPWBH8W` remained in `NEW` for more than 12 minutes. A separately submitted one-accession job for `P06493` (`bi5xaZkRL8`) also remained in `NEW` for more than 60 seconds. This indicates the asynchronous ID-mapping queue was not advancing during the observation window; HTTP 200 from other UniProt REST endpoints does not establish ID-mapping service health.

No code was changed. The resolver failed before cache or database persistence: `protein_id_mappings` remained at the pre-run state of 10 resolved `uniprot / 2026_04` rows, the local `data/cache/uniprot-idmapping/` directory remained empty, and the database transaction rolled back. GO ingestion and STRING crawling were correctly gated and were not run.

**Current disposition:** PP-14 implementation is merged, but live acceptance remains **blocked / not accepted**. The earlier STRING 12.5 bounded run mapped only 2/10 cohort proteins and produced zero eligible edges; this is not sufficient evidence to conclude that the cohort has no PPI edges. The PP-15 resolver must first complete and each cohort member must be reconciled. Do not relax exact `UniProt_AC` matching or blanket-accept `Ensembl_UniProt` aliases.

**Resume gate:** probe a one-accession UniProt ID Mapping job until it advances beyond `NEW` and reaches a terminal successful result. Then run PP-15 resolution, inspect all 10 accession outcomes, run GO ingestion, and only then rerun the bounded STRING 12.5 crawl. Review PostgreSQL/MinIO artifacts, checksums, quality report, and same-run idempotency before changing any live-acceptance checkbox.

Evidence/logs supplied by the user: `1_alembic_upgrade.log`, `2_uniprot_resolve.log`, job IDs above, and the accompanying no-partial-writes verification. No raw credentials or secrets are recorded here.
