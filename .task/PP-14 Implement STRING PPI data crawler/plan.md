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
- [ ] Select and record the exact STRING release, API version or bulk resource, endpoint, and source schema version.
- [ ] Verify the selected retrieval strategy covers interactions between proteins assigned to different request batches; document limits and completeness assumptions.
- [ ] Configure organism/taxonomy `9606`, release, confidence threshold (default `700`), timeout, bounded retries/backoff, batch size, concurrency, and caller identity.
- [ ] Define the canonical input cohort query: resolved PP-12A UniProt mappings for taxonomy `9606`; fail preflight if the eligible cohort is unexpectedly empty.
- [ ] Define UniProt-to-STRING mapping behavior, including no match, multiple matches, deprecated/obsolete accessions, isoforms, and conflicting mappings.
- [ ] Define score semantics and field mapping for combined score and all available evidence channels. Preserve native `0–1000` values.
- [ ] Record a small representative source response and schema fixture without committing a full STRING dataset.

### Step 2 — Implement cohort mapping and interaction retrieval

Implement a source adapter with deterministic batching, complete edge coverage, and resumable execution.

**To-do**
- [ ] Load the bounded canonical cohort from PP-12A and retain internal UUID, UniProt accession, taxonomy, and source snapshot provenance.
- [ ] Resolve cohort UniProt accessions to STRING protein IDs using the documented STRING mapping endpoint/resource.
- [ ] Persist the mapping crosswalk as a versioned artifact with match status, confidence/metadata returned by STRING, and reason codes for unresolved or ambiguous mappings.
- [ ] Do not create a parallel protein registry or silently write duplicate external mappings; coordinate persistent mapping ownership with PP-15.
- [ ] Implement the selected interaction retrieval method with deterministic partitions/batches and explicit request parameters.
- [ ] Ensure cross-batch interactions are not omitted; deduplicate overlapping batch responses using a stable undirected interaction key while retaining source observations.
- [ ] Capture raw response bytes (or exact downloaded source files) before parsing or normalization.
- [ ] Handle HTTP 429 and rate-limit headers, transient 5xx/network failures, invalid responses, bounded retries, and permanent failures distinctly.
- [ ] Persist per-batch checkpoints/status so a failed run can resume without re-fetching or corrupting completed partitions.
- [ ] Record partial failures and allow the run to remain incomplete/failed until all required partitions have been processed.

### Step 3 — Normalize and persist raw, validated, and rejected data

Use PP-16 conventions and PP-12 artifact metadata. Keep raw source observations immutable.

**To-do**
- [ ] Store raw STRING responses/files under the shared raw-zone layout partitioned by source, pinned release, and dataset-run/snapshot identity.
- [ ] Generate a manifest containing source/release/API version, endpoint/resource, organism, parameters, retrieval timestamps, partition/batch identifiers, object URI, byte size, checksum algorithm/value, and completion status.
- [ ] Preserve source STRING IDs for both endpoints, original source row/response provenance, combined score, and every available evidence-channel score.
- [ ] Produce a normalized interaction record with at least: `taxon_id`, `protein_id_a`, `protein_id_b`, `string_id_a`, `string_id_b`, `combined_score`, available evidence scores, `string_release`, and source snapshot/run reference.
- [ ] Canonicalize undirected endpoint ordering for the normalized logical edge key while preserving the original source endpoint order in raw data.
- [ ] Keep raw observations separate from normalized unique edges; do not collapse distinct evidence/provenance records prematurely.
- [ ] Separate raw, validated, and rejected/quarantined outputs using PP-16's shared conventions; every rejected record must have a stable reason code and source reference.
- [ ] Use deterministic partition names and atomic object writes; verify size and checksum before publishing a manifest entry as complete.
- [ ] Store artifact metadata through PP-12's existing `artifacts` / dataset-run contracts. Do not add a new relational PPI-edge table in PP-14.
- [ ] Make same-release/same-parameter reruns idempotent. A changed release or parameter set must create a distinguishable source snapshot/run, not overwrite prior raw artifacts.

### Step 4 — Validate quality and publish the downstream handoff

Validate source integrity, cohort membership, scores, mapping coverage, and output reproducibility before PP-17/PP-19 consume the dataset.

**To-do**
- [ ] Validate taxonomy, required endpoint IDs, endpoint mapping cardinality, numeric score types, and native score range `0–1000`.
- [ ] Detect and report self-loops, duplicate/reversed edges, repeated source observations, missing IDs, ambiguous mappings, out-of-cohort endpoints, and malformed rows.
- [ ] Apply the configured confidence threshold to a derived validated view; preserve below-threshold source observations in raw/quality outputs.
- [ ] Produce counts for source rows, unique logical interactions, above/below-threshold interactions, self-loops, duplicates, rejected records, unresolved/ambiguous IDs, and out-of-cohort endpoints.
- [ ] Report interaction counts by confidence bands and mapping coverage (cohort proteins mapped / eligible cohort proteins).
- [ ] Verify that normalized endpoints resolve to existing PP-12 protein UUIDs and that no endpoint was fabricated.
- [ ] Verify representative UniProt accessions and STRING IDs against PP-15's mapping contract; document ownership of any shared mapping utility.
- [ ] Test same-run rerun and interrupted-run resume, including manifest/checksum consistency and absence of duplicate logical edges.
- [ ] Publish normalized schema, manifest, source release, parameters, quality report, known limitations, and a bounded sample for PP-17/PP-19.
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

## 8. Completion notes

Record:
- STRING release, API version or bulk resource/schema, endpoint, and retrieval date.
- Organism/taxonomy, cohort snapshot/run ID, confidence threshold, batch/partition strategy, and all request parameters.
- Eligible cohort size, mapped/unmapped/ambiguous protein counts, raw rows, unique interactions, confidence distribution, duplicates, self-loops, out-of-cohort and rejected counts.
- Raw/validated/rejected artifact URIs, manifest URI, checksum algorithm/values, and dataset-run ID.
- Test commands/results, bounded live sample outcome, retry/resume/idempotency results, and deviations.
- Cross-task handoff confirmation with PP-15, PP-16, PP-17, PP-19, and PP-26/PP-27.
