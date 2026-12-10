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

- [x] Pin STRING release 12.5, taxon 9606, confidence threshold 700, and the exact PP-14 manifest/artifact checksums used for the baseline.
- [x] Pin the PP-18 primary UniProt-to-canonical-UUID snapshot schema, contract, source version, and checksum.
- [x] Record the current baseline cohort definition and sample-selection parameters.
- [x] Define candidate cohort selection criteria before inspecting outcome metrics to avoid choosing proteins solely because they produce edges.

### Step 2 — Design candidate cohort scenarios

- [ ] Define reproducible cohort scenarios (for example, 50, 100, and 500 proteins) from an explicitly approved human reference-proteome snapshot.
- [ ] Preserve deterministic ordering and record the exact selection query, snapshot version, and cohort checksum.
- [x] Ensure the selection is biologically defensible and does not use STRING interaction outcomes to choose cohort members.
- [x] Record exclusions and eligibility rules; do not silently drop unresolved proteins.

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



## 11. Step 3C — Targeted source and repository-format investigation

### Purpose

Continue from the Step 3B broad inventory without repeating filename-only discovery. The Step 3B result found 109 files under `data/`, scanned 25 content-readable candidates, identified 16 content candidates, and left 84 files unverified or unscanned. It also reconfirmed that the PP-18 snapshot is a valid 10-row baseline only. These findings do not establish that the approved reference-proteome snapshot is absent from every supported local storage format.

Step 3C must reduce the 84-file uncertainty and inspect the 16 candidate files using their actual content/schema. It must also inspect repository code and configuration to identify the project's real UniProt reference-proteome cache conventions. Do not assume a filename, schema, or cache path.

### Required investigation

- [ ] Preserve the Step 3B log and all unrelated untracked files. In particular, do not remove or overwrite `pp19a-step1-location-diagnostics.log`.
- [ ] Reconcile the Step 3B inventory counts: 109 total files, 25 content-scanned, 16 content candidates, and 84 unverified/unscanned. Explain which file types account for the unverified group. Do not count Spark checksum sidecars or generated logs as biological source evidence.
- [ ] Inspect all 16 Step 3B content candidates read-only. For JSON/JSONL, TSV/CSV, XML, and text, inspect actual keys/headers and representative records plus complete record counts where feasible. For gzip, inspect the decompressed stream without writing a decompressed copy. For Parquet, inspect footer/schema and row counts using dependencies already installed. For archives or unknown binary formats, inspect magic/signature and list/read members in memory only when safe and supported; do not extract files to disk.
- [ ] Explicitly inspect the current PP-18 mapping snapshot and manifest, PP-17 crosswalk and quality summaries, PP-14 Ensembl crosswalk evidence, STRING alias cache, and relevant manifests. Classify each by its actual semantic role. Do not treat STRING node aliases, PP-17 crosswalk rows, PP-14 Ensembl evidence, or PP-18 baseline mappings as a reference-proteome population.
- [x] Inspect repository source code, tests, CLI help, configuration examples, and dependency declarations for UniProt reference-proteome retrieval/parsing/cache conventions. Use source inspection only; do not invoke a CLI that performs network access, a crawler, or a download. Record exact source paths, functions/classes, expected fields, file formats, and configured cache roots. Distinguish implemented support from merely documented or planned support.
- [ ] Review the 84 previously unverified/unscanned files by file signature and extension. Select plausible source-bearing files for safe in-memory inspection; explicitly list any remaining uninspectable files and why. Do not assume binary means irrelevant.
- [ ] For every plausible reference-proteome candidate, validate content and metadata against exact proteome ID `UP000005640`, taxon `9606`, organism identity, source release/version, retrieval/export metadata, and a defensible checksum/size. Report actual schema names, accession field, total records, unique canonical accessions, duplicate accessions, isoform rows, invalid/missing accessions, taxon conflicts, and eligible unique canonical accessions.
- [ ] Do not count isoform accessions as separate canonical proteins. Do not silently normalize malformed identifiers. Document the exact eligibility rule before calculating the count.
- [ ] Reverify PP-18 baseline snapshot SHA-256 `3d51e64c4b2a390ebf536e5eb79741a563af67d583b5abfe38593e30e92ce44a`, size 3,400 bytes, 10 rows, schema `pp18-primary-uniprot-mapping-snapshot-1.0`, contract `primary_uniprot_mapping_to_canonical_protein_v1`, source `uniprot`, source version `2026_04`, and read-only export metadata. Do not expand its scope beyond those 10 rows.
- [ ] Keep reference-proteome availability and expanded exact mapping coverage as separate gates. Step 3C does not authorize a database query; PostgreSQL mapping coverage remains `NOT_ASSESSED` unless a later separately approved read-only DB audit is defined.
- [ ] Record all candidate paths, file signatures, sizes, SHA-256 values, actual schemas, row counts, source metadata, inspection limitations, and classification in the execution log. The log must distinguish `VERIFIED_SOURCE`, `NON_SOURCE_OR_DERIVED_ARTIFACT`, and `UNVERIFIED`.

### Repository source inspection findings (GitHub source review)

The repository-code portion of Step 3C has been inspected on `project/Protein3D-PPI`. This is a source-code review only; it does not establish that a complete local snapshot exists in the user's Codespace.

- **Implemented retrieval client:** `src/protein3d/ingestion/uniprot.py` defines `UniProtClient`, `initial_url()`, `fetch_page()`, and `iter_pages()`. It queries the UniProtKB REST API using `proteome:{proteome_accession}`, requests JSON with a configured page size up to 500, follows `Link: rel="next"`, and reads `X-Total-Results`, `X-UniProt-Release`, and `X-UniProt-Release-Date`.
- **Parser contract:** `parse_uniprot_entry()` reads `primaryAccession`, `organism.taxonId`, sequence data, protein description, and gene names. It rejects isoform accessions and malformed canonical accessions, and rejects records outside the requested taxonomy. The expected default source is `UP000005640` / taxon `9606`.
- **Bootstrap implementation:** `src/protein3d/ingestion/uniprot_bootstrap.py` implements `run_configured_bootstrap()`. The CLI is `protein3d uniprot-bootstrap` in `src/protein3d/cli.py`; it defaults to a bounded sample and requires explicit `--all` for a full-proteome run. The configured defaults are in `src/protein3d/config.py` (`uniprot_proteome_accession`, `uniprot_taxonomy_id`, `uniprot_sample_limit`, and `uniprot_page_size`). `pyproject.toml` shows no dedicated UniProt parsing dependency; the client uses the Python standard library.
- **Artifact/cache convention:** the bootstrap stores each raw API page in MinIO under `raw/uniprot_reference_proteome/{proteome}/{release}/page-*.json`, and stores a per-run manifest under `raw/uniprot_reference_proteome/{proteome}/runs/{dataset_run_id}/manifest.jsonl`. It also writes a local run manifest to the CLI-selected/default `data/manifests/` path. The source review found no implemented local full-proteome snapshot/cache reader or local cache directory convention in these modules.
- **Important limitation:** the earlier PP-12A live sample was bounded to 10 proteins. That sample and its 10-row PP-18 mapping snapshot are not evidence of a complete 500+ accession reference-proteome snapshot. The bootstrap's `--all` capability is an acquisition/import workflow that performs API, PostgreSQL, and MinIO operations; it must not be invoked as part of this read-only audit.
- **Repository-code status:** `REPOSITORY_CACHE_CONVENTION=IDENTIFIED` for the implemented remote raw-artifact/manifest layout, with **no local full-snapshot cache convention identified**. This is not equivalent to `REFERENCE_PROTEOME=VERIFIED`; the local data inventory and the remaining 84 unverified/unscanned files still require inspection in the Codespace.

### Decision rules

Report these statuses independently:

- `REFERENCE_PROTEOME=VERIFIED|MISSING|BLOCKED_UNVERIFIED`
- `ELIGIBLE_POPULATION=PASS_500|BLOCKED_BELOW_500|UNKNOWN`
- `EXPANDED_EXACT_MAPPING=VERIFIED|MISSING|UNKNOWN|NOT_ASSESSED`
- `REPOSITORY_CACHE_CONVENTION=IDENTIFIED|NOT_IMPLEMENTED|UNKNOWN`
- `STEP3_READINESS=READY_FOR_SEPARATELY_APPROVED_STEP4|BLOCKED`

A reference-proteome snapshot is VERIFIED only when its content and metadata establish the approved `UP000005640` identity, human taxon 9606, source/version, actual schema, complete record accounting, and checksum/size integrity. The eligible population passes only with at least 500 unique eligible canonical accessions. Expanded exact mapping is VERIFIED only with independently validated exact accession-to-canonical-UUID evidence, including source/version, contract, uniqueness, valid UUIDs, and lineage. The existing 10-row PP-18 snapshot cannot satisfy the expanded mapping gate.

Do not declare Step 3 READY solely because a reference-proteome file is found. If reference proteome is verified but expanded exact mappings are not, report the reference-proteome gate as passed and overall Step 3 readiness as BLOCKED. If no candidate can be verified after the targeted investigation, report MISSING only for the inspected supported local roots/formats; do not claim that external or unmounted storage was checked.

### Execution and safety contract

- Local repository inspection only. No network, API calls, download, crawler, or external source refresh.
- No PostgreSQL connection/query, MinIO access, cache mutation, decompression-to-disk, extraction-to-disk, cohort generation, Spark staging, manifest mutation, or artifact publication.
- No mapping inference, policy relaxation, or PPI edge creation.
- Use only already-installed dependencies and repository-native read-only inspection. If a format requires a missing dependency or cannot be safely inspected, mark it `UNVERIFIED`; do not install packages.
- Group terminal commands from the repository root. Use `set -o pipefail`, run the work inside a `set -Eeuo pipefail` subshell, pipe combined output through `tee` to a dedicated log under `data/reports/`, and immediately capture `STATUS=${PIPESTATUS[0]}`. Emit the numeric status, never the literal shell expression. Do not use `/tmp`.
- Preserve all unrelated worktree files and do not clean the repository.

### Step 3C acceptance criteria

- [ ] The 16 content candidates and the 84 previously unverified/unscanned files have explicit dispositions.
- [ ] Actual schemas and semantic roles are recorded; derived PP-17/PP-18/PP-14/STRING artifacts are not misclassified as the reference-proteome snapshot.
- [x] Repository code inspection identifies the real implemented UniProt cache/parser contract, or records that no implementation was found.
- [ ] Any reference-proteome candidate is validated by content, metadata, complete record accounting, and checksum/size—not filename or token matches.
- [ ] The 500-eligible-canonical-accession gate is computed using an explicit rule.
- [ ] Expanded exact mapping coverage is separately evidenced or remains UNKNOWN/NOT_ASSESSED.
- [ ] No network, database, object-store, crawler, cache, staging, or publication side effects occur.
- [ ] The final decision uses the independent statuses above and does not unblock PP-19 production processing without every required upstream gate.


### Step 3C bounded audit outcome — 2026-12-10

The final local-only audit was received from the user's Windows workspace. It ran on branch `project/Protein3D-PPI`, local HEAD `67dfdb1264db6da9bf7b1281591cbb20bcd0fb17`, with network, PostgreSQL, MinIO, crawlers, staging, and source mutations explicitly disabled.

**Inventory reconciliation**

- The current local `data/` tree contained 21 files excluding reports (22 including the audit log/report-related file at the time of the first inventory); this does not reproduce the earlier Step 3B count of 109.
- Therefore the prior 16 candidate files and 84 unverified/unscanned files cannot be reconciled by path against this current local workspace. They remain `UNVERIFIED_NOT_PRESENT_IN_CURRENT_INVENTORY`; this is not evidence that they were deleted or corrupt.
- The first inventory log attempted to hash itself while held open by `Tee-Object`; that one hash failure is an audit logging artifact, not a source-file integrity failure.

**Current local content classifications**

- `data/manifests/pp-local-uniprot-sample-10.json`: newline-delimited records despite the `.json` extension; visible records are bounded sample entries with `proteome_accession=UP000005640`, `taxonomy_id=9606`, source `uniprot`, version `2026_04`. This is a 10-record sample, not a full reference-proteome export.
- `data/manifests/pp-local-alphafold-sample-10.jsonl`: 10 AlphaFold structure artifact manifest records; derived structure manifest, not a protein population source.
- `data/manifests/pp-local-string-sample-10-20261209.jsonl`: 5 raw STRING artifact manifest records with release 12.5, taxon 9606, confidence threshold 700, cohort size 10, and artifact checksums; lineage metadata, not an approved UniProt-to-canonical-UUID population snapshot.
- `data/cache/string/12.5/9606.protein.aliases.txt.gz`: STRING protein alias source with Ensembl protein IDs in the inspected header/sample; not a canonical project UUID mapping snapshot.
- `data/cache/string/12.5/9606.protein.links.detailed.txt.gz`: STRING detailed-links source; its header contains protein endpoints and evidence-score columns. It is interaction source data, not a cohort or canonical mapping snapshot.
- The version-comparison STRING 12.0 and 12.5 alias gzip files show the same inspected header/sample and are not independent UniProt reference-proteome snapshots.
- `data/evidence/pp14b1/verified-ensembl-crosswalk.json`: reviewed PP-14 corroboration snapshot with 3 approved UniProt-to-Ensembl candidates and 7 rejected accessions; explicitly limited to reviewed snapshot evidence and live revalidation. It is not a full reference-proteome or canonical UUID map.
- Ten processed structure JSONL files contain parsed mmCIF atom/chain/validation records (one structure record per file); they are derived structural outputs, not a protein population source.
- Recovery tarballs are database/object-store volume backups and were not extracted or inspected as protein-population files in this audit.

**Independent readiness statuses**

- `REFERENCE_PROTEOME=MISSING_IN_INSPECTED_LOCAL_DATA_ROOT`: no complete, content-verified `UP000005640` reference-proteome snapshot was found among the 21 current local data files. The 10-row UniProt sample does not qualify.
- `ELIGIBLE_POPULATION=UNKNOWN`: no full snapshot exists in the inspected inventory from which to calculate the 500-unique-canonical-accession gate.
- `EXPANDED_EXACT_MAPPING=NOT_ASSESSED`: the expected local PP-18 mapping snapshot path and PP-17 crosswalk paths were absent; no PostgreSQL or MinIO access was authorized. The previously verified 10-row PP-18 snapshot remains baseline-only and cannot establish expanded coverage.
- `REPOSITORY_CACHE_CONVENTION=IDENTIFIED`: repository code inspection identifies the implemented remote MinIO raw-page/manifest layout, but no local full-proteome snapshot reader/cache convention was found.
- `STEP3_READINESS=BLOCKED`.

**Bounded conclusion**

Step 3C is closed as a bounded investigation with a BLOCKED outcome, not as a successful data-readiness gate. Do not repeat inventory or broaden local searches without new evidence or a separately approved source. Step 4 endpoint co-coverage and cohort scenario comparison cannot proceed because the population and expanded exact-mapping gates are not met. No PP-19 production edge staging or PP-20 publication is authorized.

**Plan checkbox correction**

The Step 2 checkboxes that claim scenarios were materialized from an explicitly approved reference-proteome snapshot and that a snapshot-specific query/version/checksum was pinned are not supported by the current evidence. They remain incomplete until such a snapshot is approved and verified. The non-outcome-biased selection principle and exclusion/eligibility design can remain documented as design work.
