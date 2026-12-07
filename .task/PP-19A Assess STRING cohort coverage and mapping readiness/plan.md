# PP-19A — Assess STRING cohort coverage and mapping readiness

## 1. Objective

Evaluate whether a larger, scientifically defensible human protein cohort can improve exact STRING endpoint coverage enough to support a future PP-19/PP-20 PPI dataset, without changing the approved PP-14 identity policy or manufacturing interaction edges.

This is a planning and read-only assessment task. It does not reopen PP-14, publish PPI data, or authorize source acquisition.

## 2. Context and evidence

The pinned PP-14 STRING 12.5 / taxon 9606 run used a cohort of 10 proteins. Exact identity validation mapped 3 cohort proteins to STRING identifiers and left 7 unresolved. A read-only analysis of the verified raw detailed-links artifact (10,826,054 rows) found:

- 883 rows with a mapped identifier in endpoint A.
- 883 rows with a mapped identifier in endpoint B.
- 1,766 rows with exactly one mapped endpoint.
- 0 rows with both endpoints mapped.
- 10,824,288 rows with neither endpoint mapped.
- 565,728 raw rows with combined score >=700, but none with both endpoints mapped.

Therefore, the absence of accepted PPI edges is explained by zero co-mapped endpoint pairs in this cohort, not by a lack of high-confidence observations in the raw source or by the threshold alone.

Evidence logs:
- `data/reports/pp14-validated-interaction-investigation.log`
- `data/reports/pp14-raw-interaction-crosswalk-analysis.log`

The raw artifact checksums and sizes were verified during the investigation. The analysis did not access PostgreSQL or MinIO and did not write staging data.

## 3. Scope and boundaries

### In scope

- Define criteria for selecting a larger, reproducible human protein cohort.
- Assess exact identifier resolution coverage using already available, checksum-verified artifacts and approved mapping contracts.
- Measure endpoint co-coverage and the number of candidate interactions whose two endpoints can be resolved to canonical project UUIDs.
- Compare candidate cohort sizes and report coverage, unresolved reasons, and limitations.
- Recommend whether the current evidence supports a separately approved source-refresh or cohort-expansion task.

### Out of scope

- Changing PP-14 identity matching, alias namespaces, confidence threshold, taxon, or self-loop policy.
- Gene-symbol inference, sequence-similarity fallback, fuzzy matching, or guessing canonical UUIDs.
- Treating STRING node-level corroboration as transcript/isoform/sequence identity proof.
- Using raw STRING links as validated PPI input or publishing edges from this assessment.
- Re-running crawlers, downloading refreshed source files, modifying manifests, or writing to MinIO.
- PostgreSQL writes, schema changes, or modifications to PP-17/PP-18 outputs.
- Starting PP-19 production edge staging or unblocking PP-20 based solely on projected coverage.

Any source refresh, network acquisition, policy change, database write, or artifact publication requires a separate explicit approval.

## 4. Step-by-step assessment

### Step 1 — Freeze the assessment contract

- [ ] Pin STRING release 12.5, taxon 9606, confidence threshold 700, and the exact PP-14 manifest/artifact checksums used for the baseline.
- [ ] Pin the PP-18 primary UniProt-to-canonical-UUID snapshot schema, contract, source version, and checksum.
- [ ] Record the current baseline cohort definition and sample-selection parameters.
- [ ] Define candidate cohort selection criteria before inspecting outcome metrics to avoid choosing proteins solely because they produce edges.

### Step 2 — Design candidate cohort scenarios

- [ ] Define reproducible cohort scenarios (for example, 50, 100, and 500 proteins) from an explicitly approved human reference-proteome snapshot.
- [ ] Preserve deterministic ordering and record the exact selection query, snapshot version, and cohort checksum.
- [ ] Ensure the selection is biologically defensible and does not use STRING interaction outcomes to choose cohort members.
- [ ] Record exclusions and eligibility rules; do not silently drop unresolved proteins.

If the required reference-proteome snapshot is not already available locally and verified, stop and request separate approval before acquiring it.

### Step 3 — Measure exact mapping coverage

- [ ] Resolve candidate UniProt accessions only through the existing approved exact-identity contracts and available verified mapping evidence.
- [ ] Join resolved accessions to the canonical UUID snapshot using exact keys only.
- [ ] Report mapped, unresolved, ambiguous, duplicate, and invalid/conflicting records separately.
- [ ] Verify uniqueness and referential integrity of every accepted accession-to-UUID association.
- [ ] Do not infer mappings for unresolved records.

### Step 4 — Measure STRING endpoint co-coverage

- [ ] Use only the pinned, checksum-verified STRING aliases and detailed-links artifacts for a local read-only analysis.
- [ ] Measure endpoint-A coverage, endpoint-B coverage, exactly-one-endpoint coverage, both-endpoints coverage, and neither-endpoint coverage.
- [ ] Measure score bands for all raw rows and separately for rows with both endpoints mapped.
- [ ] Count unique canonical endpoint pairs only after both endpoints have exact, unambiguous canonical UUID mappings.
- [ ] Report self-loops, duplicate source pairs, out-of-cohort observations, and any excluded/conflicting mappings with explicit reason codes.
- [ ] Preserve source identifiers and artifact lineage in all analysis outputs.

The analysis must distinguish node mapping coverage from edge co-coverage. A higher number of mapped proteins does not guarantee any co-mapped interactions.

### Step 5 — Compare scenarios and make a decision

- [ ] Compare scenarios using cohort size, exact mapping rate, unresolved rate, both-endpoint coverage, unique candidate pair count, and confidence distribution.
- [ ] Include the 10-protein PP-14 baseline as a reference row.
- [ ] Explain uncertainty, source-version limitations, and potential selection bias.
- [ ] Recommend one of: retain current cohort; approve a larger cohort using already available evidence; or request a separately approved source refresh / identity investigation.
- [ ] Do not call a candidate pair a validated production PPI edge until it passes the complete PP-19 contract and all upstream readiness gates.

### Step 6 — Handoff

- [ ] Publish a read-only assessment report, reproducible command/runbook, cohort definitions, checksums, and machine-readable summary.
- [ ] Document whether PP-19 production readiness remains blocked and why.
- [ ] Update PP-20 only through a separately reviewed change if its dependency assumptions need clarification; do not silently change downstream contracts.

## 5. Deliverables

- Candidate cohort definitions and deterministic selection metadata.
- Read-only mapping and endpoint co-coverage report for each scenario.
- Machine-readable summary with counts, reason codes, source versions, and checksums.
- Reproducible runbook and execution log under `data/reports/`.
- Recommendation and explicit list of actions requiring separate approval.

## 6. Acceptance criteria

- [ ] Baseline figures reproduce the verified PP-14 result: cohort 10, mapped 3, unresolved 7, exactly-one-endpoint rows 1,766, both-endpoints rows 0.
- [ ] Every candidate cohort is deterministic, version-pinned, and independently justified.
- [ ] All accepted mappings use exact approved identity evidence and canonical UUIDs.
- [ ] Node coverage and edge co-coverage are reported as separate metrics.
- [ ] Confidence distributions are reported separately for all raw rows and both-endpoints-mapped rows.
- [ ] No policy relaxation, inferred mapping, crawler execution, DB/MinIO write, staging output, or PPI publication occurs.
- [ ] The report clearly states that this assessment does not itself unblock PP-19 or authorize PP-20 PPI publication.

## 7. Testing and verification

- **Reproducibility:** repeat each scenario and compare logical summaries and cohort checksums.
- **Identity:** assert exact-key joins, uniqueness, canonical UUID validity, and zero inferred associations.
- **Accounting:** assert endpoint categories are mutually exclusive and sum to the total source-row count.
- **Lineage:** verify source manifest, artifact checksums, mapping snapshot checksum, and cohort snapshot checksum.
- **Safety:** confirm read-only operation and absence of database, object-store, crawler, and staging writes.

## 8. Dependencies and coordination

- **Upstream evidence:** PP-14 investigation findings; PP-17 verified raw artifact lineage; PP-18 canonical UUID mapping snapshot.
- **Downstream:** PP-19 remains blocked until a validated interaction artifact and complete endpoint-resolution evidence are available. PP-20 must consume only PP-19 cleaned edges and must not infer or synthesize PPI rows.
- **Related plans:** PP-17 Spark ingestion; PP-18 canonical identifier integration; PP-19 PPI cleaning; PP-20 protein master and PPI Parquet publication.

## 9. Completion notes

Record the executed cohort scenarios, exact commands, report/log paths, source and cohort checksums, mapping and co-coverage metrics, deviations, and the decision for any separately approved follow-up.

## 10. Step 3A/3B — Local source availability and expanded inventory gate

### Purpose and current finding

The first Step 3 audit verified the pinned PP-18 snapshot as baseline-only (10 rows) and found zero reference-proteome candidates using filename-based discovery. This is evidence that the source was not found by that filter; it is **not** proof that a differently named or differently formatted local snapshot does not exist.

Before expanded mapping or Step 4, perform a broader local-only inventory. The main plan is the authoritative runbook; do not create a separate step file for this work.

### Required audit procedure

- [ ] Inventory files recursively under existing repository data roots, including `data/cache/`, `data/evidence/`, `data/raw/`, and relevant other `data/` subdirectories. Do not limit discovery to filenames containing “UniProt”, “proteome”, “9606”, or “UP000005640”.
- [ ] Record each candidate's path, file signature/type, byte size, modification time, and SHA-256. Do not treat filename alone as evidence.
- [ ] Identify plausible JSON/JSONL, TSV/CSV, XML, text, compressed, and Parquet sources using directory context, file signatures, metadata, and content. Inspect candidates read-only with existing dependencies; do not decompress to disk, convert, rewrite, or create artifacts.
- [ ] Search candidate metadata/content for exact reference proteome `UP000005640`, taxon `9606`, human organism, source release/version, and export/retrieval metadata. If content cannot safely or completely be inspected, classify it as unverified.
- [ ] For each plausible reference-proteome candidate, report actual schema field names, canonical accession field, total records, unique accessions, duplicates, isoforms, missing/invalid accessions, taxon conflicts, and eligible unique canonical accessions.
- [ ] Require content/metadata to establish both `UP000005640` and taxon `9606`, and at least 500 eligible unique canonical accessions. Filename matches without this evidence are not accepted.
- [ ] Reverify PP-18 snapshot SHA-256 `3d51e64c4b2a390ebf536e5eb79741a563af67d583b5abfe38593e30e92ce44a`, size 3,400 bytes, 10 rows, schema `pp18-primary-uniprot-mapping-snapshot-1.0`, contract `primary_uniprot_mapping_to_canonical_protein_v1`, source `uniprot`, source version `2026_04`, and read-only export metadata. Its status remains `VERIFIED_BASELINE_ONLY`.
- [ ] Inventory any other local mapping evidence separately. PP-17 STRING crosswalk, PP-14 Ensembl crosswalk, STRING aliases, and STRING node IDs are not substitutes for approved exact UniProt-to-canonical-UUID mapping evidence.
- [ ] Expanded exact mapping coverage remains `UNKNOWN` unless independent evidence proves exact accession-to-canonical-UUID associations, uniqueness, UUID integrity, source/version, contract, and checksum lineage.
- [ ] Database mapping coverage is `NOT ASSESSED` in this audit. No PostgreSQL query is included or implied.
- [ ] Report four independent statuses: `REFERENCE_PROTEOME=VERIFIED|MISSING|BLOCKED_UNVERIFIED`; `ELIGIBLE_POPULATION=PASS_500|BLOCKED_BELOW_500|UNKNOWN`; `EXPANDED_EXACT_MAPPING=VERIFIED|MISSING|UNKNOWN`; `STEP3_READINESS=READY_FOR_SEPARATELY_APPROVED_STEP4|BLOCKED`.
- [ ] Do not report READY unless both the approved reference-proteome population and required expanded exact mapping evidence are independently verified. Otherwise stop before cohort materialization and Step 4.

### Execution and safety contract

This audit is local-only and read-only. No network, download, crawler, PostgreSQL, MinIO, cache mutation, cohort generation, Spark staging, artifact publication, or PPI edge creation. Any acquisition, refresh, database read, mapping expansion, or artifact write requires separate explicit approval.

Run terminal checks as one grouped command from the repository root. Use `set -o pipefail`, put `set -Eeuo pipefail` inside the logged subshell, capture `STATUS=${PIPESTATUS[0]}` immediately after the `tee` pipeline, and write logs under `data/reports/` (never `/tmp`). Emit a real numeric `COMMAND_EXIT_STATUS`; never print the literal shell expression or allow a later successful command to mask an earlier failure. Preserve unrelated untracked files, including `pp19a-step1-location-diagnostics.log`.

### Step 3A/3B acceptance criteria

- [ ] Inventory is broader than filename matching and reports all plausible local candidates.
- [ ] Reference-proteome identity, taxon, schema, release, checksum, and eligible population are content/metadata verified.
- [ ] The 500-accession eligibility gate is explicit and fail-closed.
- [ ] PP-18 remains explicitly baseline-only; expanded mapping is independently evidenced or remains UNKNOWN/MISSING.
- [ ] No database/object-store/network access or source mutation occurs.
- [ ] PP-19 remains BLOCKED unless every upstream evidence gate is independently satisfied.

