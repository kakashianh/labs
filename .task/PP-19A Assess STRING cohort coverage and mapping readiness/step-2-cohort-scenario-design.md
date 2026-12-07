# PP-19A Step 2 — Candidate cohort scenario design

## 1. Purpose and status

Define a reproducible, outcome-independent design for comparing human protein cohorts of 50, 100, and 500 proteins against the existing 10-protein PP-14 baseline.

This document is a design/runbook contract only. It does not select accessions, generate cohort files, calculate mapping coverage, inspect STRING interaction outcomes, or execute an assessment. Step 2 is complete when this design is reviewed and accepted. Cohort materialization and analysis belong to later, separately approved execution steps.

## 2. Verified starting point

Step 1 completed with `AUDIT_RESULT=PASS` and `COMMAND_EXIT_STATUS=0`.

Pinned inputs established by Step 1:

| Input | Contract |
|---|---|
| Organism | Human |
| NCBI taxon | `9606` |
| UniProt reference proteome identifier | `UP000005640` |
| STRING release | `12.5` |
| STRING confidence threshold | `700` on the `0..1000` scale |
| PP-14 baseline cohort | 10 proteins |
| PP-14 baseline mapping | 3 mapped, 7 unresolved |
| PP-18 primary mapping snapshot | 10 resolved rows, source version `2026_04` |
| PP-17 crosswalk | 10 rows: 3 mapped, 7 unresolved |
| STRING aliases SHA-256 | `b65f730b993ed0c1bd72edf4565d3d425db42861101b29699704810e8f125680` |
| STRING detailed-links SHA-256 | `2c447172e6440e77d019a19ebfc608b9fa9cac6501461b432868f0b0d359ba51` |
| PP-18 snapshot SHA-256 | `3d51e64c4b2a390ebf536e5eb79741a563af67d583b5abfe38593e30e92ce44a` |

Important limitation: the PP-18 canonical mapping snapshot currently covers only the existing 10-protein baseline. Step 1 did not establish that a complete, checksum-verified UniProt reference-proteome snapshot or a larger exact mapping set is available locally. Do not treat the 10-row PP-18 snapshot as a mapping source for additional proteins.

## 3. Scenario definitions

The assessment will compare these four cohorts:

| Scenario ID | Target size | Role |
|---|---:|---|
| `baseline-10` | 10 | Reproduce the pinned PP-14 / PP-17 / PP-18 baseline |
| `candidate-50` | 50 | Small coverage probe |
| `candidate-100` | 100 | Medium coverage probe |
| `candidate-500` | 500 | Larger coverage probe |

The three candidate scenarios must be nested: every accession in `candidate-50` is also in `candidate-100`, and every accession in `candidate-100` is also in `candidate-500`. This makes changes between scenario sizes interpretable and avoids comparing unrelated samples.

The original 10-protein baseline remains a separately reported reference cohort. Do not force its members into the candidate samples: doing so would change the sampling design and could bias the candidate coverage estimates. Report any overlap with the baseline explicitly.

## 4. Candidate population and eligibility contract

Candidate accessions may be selected only from an already available, explicitly approved, checksum-verified snapshot of UniProt human reference proteome `UP000005640`.

Before cohort selection, a later execution step must establish all of the following from the actual snapshot and its metadata:

1. The snapshot identifies reference proteome `UP000005640` and human taxon `9606`.
2. The snapshot version/release, retrieval or export metadata, file path, byte size, and SHA-256 are recorded.
3. The record schema is inspected; the selection must use the actual field names and must not assume a schema.
4. Each eligible record represents one canonical protein accession. Isoform rows, duplicate accessions, missing accessions, invalid accessions, and conflicting taxon records must be identified and reported, not silently coerced or dropped.
5. The number of eligible unique canonical accessions is at least 500. If fewer than 500 pass the eligibility contract, stop and report the available population; do not lower the target sizes silently.
6. The baseline's 10 accessions are checked against the candidate population and overlap is reported, but baseline membership does not override the sampling rule.

If this snapshot is not already present locally and verifiable, stop. Acquiring or refreshing it requires separate explicit approval. Do not access the network, rerun a crawler, or download a replacement during this task.

## 5. Deterministic selection rule

To prevent outcome-driven cohort construction, candidate selection must be independent of STRING aliases, STRING links, confidence scores, mapping success, PPI edges, and any coverage metric.

After the eligible accession universe is frozen and validated:

1. Normalize each accession using the source's documented canonical accession field. Do not strip or rewrite accession content based on guesswork.
2. Reject the selection run if eligible accessions are missing, duplicated, invalid, or taxonomically conflicting; report the records and reason codes.
3. For each eligible accession, calculate a stable ranking key:
   `SHA256("pp19a-cohort-v1:" + canonical_accession)`.
4. Sort by the ranking key ascending, with canonical accession ascending as a deterministic tie-breaker.
5. Select the first 50, first 100, and first 500 accessions from that one ordered population to form nested candidate cohorts.
6. Record the exact seed string, algorithm, population count, ordered-population checksum, selected accession list, and each cohort checksum.

This is a deterministic simple-random-style sampling design over the frozen eligible accession universe. It is suitable for an outcome-independent coverage probe; it must not be described as a stratified or fully biologically representative sample. The final report must disclose that sampling limitation. Any future stratified design would require a separately reviewed contract based on verified source metadata, not post-hoc STRING outcomes.

## 6. Mapping contract for later assessment

For each candidate accession, later mapping assessment may use only exact, approved identity evidence and a canonical UUID association supported by the approved PP-18 mapping contract.

- Exact accession equality only; no gene-symbol inference, fuzzy matching, sequence-similarity fallback, or guessed UUID.
- A STRING identifier must be accepted only through the approved exact identity evidence under the unchanged PP-14 policy.
- A canonical UUID must be joined through an exact, unique primary UniProt-to-canonical mapping.
- The current 10-row PP-18 snapshot can support only accessions actually present in that snapshot. It cannot authorize UUIDs for new candidate accessions.
- Classify each candidate as mapped, unresolved, ambiguous, duplicate, invalid, or conflicting, with explicit reason codes. Do not silently omit unresolved accessions.
- If exact mapping evidence for the expanded candidate population is unavailable, report the coverage that can be established and mark the remaining mapping work blocked. Do not refresh or acquire new mappings without separate approval.

Node-level STRING mapping coverage and two-endpoint interaction co-coverage must remain separate metrics.

## 7. Comparison and reporting contract

For each scenario, report at minimum:

### Cohort accounting
- target and actual cohort size;
- unique eligible accessions;
- baseline overlap;
- exclusions and reason-code counts;
- cohort source version, checksum, selection seed, and algorithm.

### Exact identity coverage
- mapped, unresolved, ambiguous, duplicate, invalid, and conflicting accessions;
- exact mapping rate and unresolved rate;
- number of unique canonical UUIDs;
- evidence and mapping snapshot lineage.

### STRING endpoint co-coverage
- endpoint-A mapped rows;
- endpoint-B mapped rows;
- exactly-one-endpoint mapped rows;
- both-endpoints mapped rows;
- neither-endpoint mapped rows;
- unique canonical endpoint pairs only where both endpoints have exact, unambiguous canonical UUIDs;
- self-loops, duplicate source pairs, and excluded observations with reason codes.

### Confidence distribution
- raw source score bands across all source rows;
- score bands separately for rows with both endpoints mapped;
- threshold `700` retained unchanged.

Endpoint categories must be mutually exclusive and sum to the total number of input source rows. Raw score distributions must not be confused with distributions among rows whose two endpoints are mapped.

## 8. Execution gates and safety boundaries

This design does not authorize cohort materialization or coverage analysis. Before a later execution:

- [ ] Confirm the approved reference-proteome snapshot already exists locally and passes checksum/metadata validation.
- [ ] Confirm the candidate population schema and eligibility rules against the actual file.
- [ ] Confirm that all 500 candidate accessions can be selected without relaxing the eligibility contract.
- [ ] Confirm which exact mapping evidence is already available for those accessions.
- [ ] Freeze the candidate population checksum and deterministic selection metadata before inspecting STRING outcomes.
- [ ] Obtain separate approval for any new source acquisition, mapping refresh, network access, database write, MinIO write, cache mutation, Parquet staging, or artifact publication.

Always prohibited in this assessment:

- changing PP-14 identity policy, taxon, STRING release, or confidence threshold;
- gene-symbol inference, sequence similarity, fuzzy matching, or guessed canonical UUIDs;
- choosing cohort members based on STRING interaction results or mapping success;
- using raw STRING links as validated production PPI input;
- creating or publishing production PPI edges;
- PostgreSQL/MinIO writes or schema changes;
- PP-19 production edge staging or PP-20 publication.

Only the explicitly approved local assessment outputs and execution logs may be written in a later execution step. Do not overwrite pinned source, cache, manifest, or existing Parquet artifacts.

## 9. Acceptance criteria for Step 2 design

- [ ] Baseline-10, candidate-50, candidate-100, and candidate-500 are defined.
- [ ] Candidate scenarios are nested and derived from one frozen eligible population.
- [ ] Selection is deterministic and independent of STRING interaction or mapping outcomes.
- [ ] Eligibility and schema validation rules are explicit and fail closed.
- [ ] The design does not assume that a larger reference-proteome snapshot or expanded mapping snapshot already exists.
- [ ] The 10-row PP-18 snapshot is not misrepresented as covering the expanded cohort.
- [ ] Exact identity rules and canonical UUID requirements remain unchanged.
- [ ] Node mapping and edge co-coverage are reported separately.
- [ ] No acquisition, refresh, crawler, DB/MinIO write, staging, or PPI publication is authorized.
- [ ] Limitations and separate-approval gates are explicit.

## 10. Handoff

After review and merge of this design, the next work item is a source-availability and schema assessment for the candidate population and exact mapping evidence. That assessment must first establish whether the required approved snapshot and mapping evidence already exist locally. If not, stop and request separate approval; do not acquire them implicitly.

A successful Step 2 design review does not itself mean candidate cohorts have been generated, mapping coverage has improved, PP-19 is unblocked, or PP-20 is ready.
