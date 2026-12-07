# PP-19 — Clean and validate canonical PPI interactions

## 1. Objective

Produce a biologically consistent, reproducible staging dataset of high-confidence human protein-protein interactions (PPI), where **both endpoints are resolved to existing project-owned canonical protein UUIDs**. Preserve source evidence, confidence scores, rejection reasons, and complete lineage so PP-20 can build the protein master and publish the final PPI Parquet datasets.

PP-19 processes validated interaction records only. It must not infer interactions from protein mappings, reconstruct a validated dataset from raw STRING links, or weaken upstream identity decisions.

## 2. Scope, dependencies, and boundaries

### Upstream dependencies

- PP-14: STRING source acquisition and source-specific validation.
- PP-15: external identifier resolution and mapping contracts.
- PP-17: manifest-driven Spark staging and artifact lineage.
- PP-18: exact source-to-canonical UUID association staging.
- PP-12: canonical protein UUID and mapping schema.

### Downstream consumers

- PP-20: protein master and final PPI Parquet datasets.
- PP-26/PP-27: JanusGraph schema and graph import.
- PP-29/PP-36: network analytics and graph-based prediction.

### Ownership boundary

- **PP-17** reads manifest-published source artifacts and creates typed source staging.
- **PP-18** resolves source identities to existing canonical protein UUIDs.
- **PP-19** validates interaction endpoints, applies documented interaction policies, deduplicates, and produces cleaned edge staging plus quality reports.
- **PP-20** combines protein master data and publishes the final canonical datasets.

PP-19 must not create or mutate canonical protein records, generate replacement UUIDs, write to PostgreSQL, build JanusGraph objects, or publish the final protein master/PPI dataset owned by PP-20.

## 3. Non-negotiable data and identity rules

1. Read only validated interaction artifacts discoverable through their published manifests and PP-17 staging outputs.
2. Never scan arbitrary MinIO prefixes, infer object keys, or substitute raw STRING links when a validated interaction artifact is missing.
3. A PP-18 canonical association establishes protein identity only; it is not evidence that two proteins interact.
4. An interaction is eligible only when **both** endpoints independently resolve to valid canonical UUIDs through the approved PP-18 association output.
5. Preserve unresolved, ambiguous, invalid, and conflicting records with explicit reason codes. Never use gene symbols, fuzzy matching, sequence similarity, or unverified STRING node IDs as identity fallbacks.
6. Do not change PP-14 mapping policy, source validation, or historical run results within PP-19.
7. Distinguish a missing/unavailable source artifact from a valid, published artifact containing zero interaction rows. They must have different statuses and quality-report outcomes.

## 4. Step-by-step implementation and to-do

### Step 0 — Source readiness and contract audit

Before implementing or running interaction transformations:

- [ ] Locate the PP-14 validated interaction artifact through its published manifest.
- [ ] Verify manifest checksum, artifact checksum, byte size, schema version, source release, taxon, and validation status.
- [ ] Verify the corresponding PP-17 staging output and its source manifest/artifact lineage.
- [ ] Verify the PP-18 canonical association output, snapshot lineage, schema, and quality summary.
- [ ] Confirm that the interaction endpoint identifiers are join-compatible with the PP-18 association keys.
- [ ] Record the upstream confidence policy, score semantics, and any filters already applied by PP-14.
- [ ] Produce a readiness report with explicit states such as `READY`, `BLOCKED_UPSTREAM`, and `VALID_EMPTY`.

**Current known readiness at plan revision:** PP-14 has not published a validated STRING interaction artifact (`validated_interactions=NOT_PUBLISHED`). PP-18 has produced 3 accepted canonical associations and 7 unresolved associations for the bounded cohort of 10. Therefore production interaction processing is currently **BLOCKED_UPSTREAM**. Do not create edges from the 3 associations or read raw STRING links as a workaround. Unit tests may use clearly labelled synthetic fixtures, but they do not count as production data validation.

### Step 1 — Define interaction schema and cleaning policy

- [ ] Define a versioned input interaction schema using explicit field types.
- [ ] Define a versioned cleaned-edge staging schema with canonical endpoint UUIDs, original source endpoint identifiers, original confidence/evidence fields, source release, and lineage.
- [ ] Restrict the current cohort to human taxon `9606`; validate source taxon rather than inferring it.
- [ ] Document STRING combined-score scale and valid range (0–1000).
- [ ] Document the effective confidence threshold and whether it was already applied upstream. Preserve the original score; do not rescale or silently apply a second, different policy.
- [ ] Define self-loop handling explicitly (default: reject/quarantine with a reason code unless a reviewed project decision says otherwise).
- [ ] Define undirected-edge canonicalization using a stable ordering of canonical UUIDs.
- [ ] Define duplicate-row and evidence aggregation semantics before implementation; aggregation must be deterministic and retain source-row provenance.

### Step 2 — Resolve both interaction endpoints

- [ ] Join endpoint A and endpoint B independently against PP-18 canonical association staging using exact approved source identifiers.
- [ ] Require exactly one valid canonical association for each endpoint.
- [ ] Validate UUID syntax, non-null values, taxon compatibility, and source/version compatibility.
- [ ] Preserve original STRING identifiers and source accessions alongside canonical UUIDs.
- [ ] Route records with unresolved, ambiguous, missing, duplicate, or conflicting endpoint associations to a reason-coded rejected/quarantine output.
- [ ] Accept no edge with only one resolved endpoint.

Suggested reason-code families (final names must be frozen in the schema contract):

- `ENDPOINT_A_UNRESOLVED`, `ENDPOINT_B_UNRESOLVED`
- `ENDPOINT_A_AMBIGUOUS`, `ENDPOINT_B_AMBIGUOUS`
- `ENDPOINT_A_MAPPING_MISSING`, `ENDPOINT_B_MAPPING_MISSING`
- `ENDPOINT_MAPPING_CONFLICT`
- `INVALID_ENDPOINT_UUID`
- `TAXON_MISMATCH`
- `SOURCE_VERSION_MISMATCH`
- `INVALID_INTERACTION_RECORD`

### Step 3 — Filter, canonicalize, and deduplicate

- [ ] Apply the documented taxon and confidence policies using the original source values.
- [ ] Validate score presence, integer representation, and range 0–1000.
- [ ] Handle self-interactions according to the approved policy and retain a reason code for rejected records.
- [ ] Canonicalize undirected edges by ordering the two canonical UUIDs consistently.
- [ ] Derive a stable edge key from the canonical endpoint pair and a documented edge/source namespace.
- [ ] Detect duplicate source rows and duplicate canonical endpoint pairs.
- [ ] Apply the documented deterministic aggregation policy; preserve original scores and all relevant evidence/source-row provenance rather than silently discarding evidence.
- [ ] Ensure output does not depend on Spark partition order, task scheduling, or nondeterministic aggregation.

### Step 4 — Quality report and downstream handoff

- [ ] Report source/readiness status, input rows, accepted edges, rejected rows, quarantined rows, and duplicate rows.
- [ ] Report endpoint resolution outcomes separately for endpoint A and endpoint B.
- [ ] Report counts by rejection reason, taxon, source release, and confidence band.
- [ ] Report self-loop and duplicate handling outcomes.
- [ ] Validate edge-key uniqueness, endpoint UUID validity, endpoint membership in accepted canonical associations, and score bounds.
- [ ] Verify deterministic logical output for repeated runs with identical input snapshots and parameters.
- [ ] Publish versioned **cleaned edge staging** artifacts, schema, manifest/lineage, quality report, sample records, and known limitations for PP-20.
- [ ] Document that PP-20 owns final protein master and final PPI Parquet publication.

## 5. Deliverables

- Readiness/contract audit and explicit blocked behavior.
- Versioned input, cleaned-edge, and rejected/quarantine schemas.
- Reproducible PySpark transformations and CLI/job entry point.
- Reason-coded rejected/quarantine output with source lineage.
- Cleaned edge staging artifacts and quality report when validated source data becomes available.
- Unit/integration/data-regression tests and downstream PP-20 handoff notes.

## 6. Acceptance criteria

- [ ] No raw-link fallback or arbitrary object-prefix scanning.
- [ ] Missing validated interaction artifact is reported as `BLOCKED_UPSTREAM`; valid published zero-row input is reported as `VALID_EMPTY`.
- [ ] No PPI edge is inferred from a canonical protein association alone.
- [ ] Both endpoints of every accepted edge resolve uniquely to existing canonical UUIDs.
- [ ] No synthetic UUIDs, gene-symbol inference, fuzzy matching, sequence-similarity fallback, or PP-14 policy changes.
- [ ] Source score and evidence semantics are preserved and documented.
- [ ] Undirected edge keys are stable and unique after deterministic deduplication.
- [ ] Every rejected/quarantined record has an explicit reason code and source lineage.
- [ ] Output schema, manifest, checksums, source versions, and quality report are complete.
- [ ] Fixed-snapshot reruns produce logically identical outputs.
- [ ] Unit tests, Spark integration tests, representative data tests (when source-ready), Ruff, Mypy, and CI pass.
- [ ] PP-20 handoff is documented; PP-19 does not publish PP-20-owned final datasets.

## 7. Testing strategy

- **Unit:** exact endpoint joins, missing/ambiguous/conflicting mappings, taxon/version mismatches, invalid UUIDs, score validation, self-loops, undirected canonicalization, duplicate aggregation, and reason-code behavior.
- **Synthetic fixtures:** use small, explicitly synthetic records to exercise transformations while upstream production data is blocked. Label these fixtures and reports clearly; never present them as STRING production results.
- **Integration:** manifest/checksum validation, PP-17 staging reads, PP-18 association reads, Spark transformations, output writes, and lineage verification.
- **Data regression:** fixed-snapshot counts, score distributions, rejection reasons, edge uniqueness, endpoint integrity, and deterministic logical comparisons.
- **Performance:** inspect partitioning, shuffle, skew, and memory only after a validated representative interaction artifact is available.

## 8. Cross-task handoff

- **Upstream:** PP-14 validated STRING interactions; PP-17 manifest-driven staging; PP-18 canonical association staging.
- **Downstream:** PP-20 cleaned-edge consumption and final PPI Parquet publication; PP-26/PP-27 graph schema/import; PP-29/PP-36 analytics and prediction.
- **Handoff contract:** publish schema version, sample records, source manifest/artifact URIs and checksums, run parameters, source versions, quality report, output manifest, and known limitations. Coordinate breaking changes with downstream consumers.

## 9. Completion notes

Record readiness status, exact source manifest and artifact versions, job parameters, output URIs, row counts, quality metrics, test results, CI run, and deviations. If blocked upstream, record the missing artifact and keep production edge outputs unpublished rather than manufacturing an empty or inferred dataset.
