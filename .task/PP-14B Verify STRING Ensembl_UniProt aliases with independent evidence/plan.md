# PP-14B — Verify STRING Ensembl_UniProt aliases with independent evidence

## 1. Objective

Extend PP-14 STRING 12.5 cohort mapping so an exact STRING alias whose source is Ensembl_UniProt can be considered only when its relationship to the UniProt accession and STRING protein ID is independently verified. Preserve exact identifier matching, human taxonomy, one-to-one cardinality, ambiguity rejection, immutable source evidence, and existing internal protein UUID ownership.

The immediate evidence is the 2026-12-03 bounded STRING 12.5 run: 10 cohort proteins, 2 mapped, 8 unresolved, 0 ambiguous, 0 accepted interactions. The investigation report established that all 10 exact accessions occur in the exact aliases file consumed by that run; 8 occur only under Ensembl_UniProt, while 2 also have UniProt_AC rows. For this 10-protein cohort, each accession maps to one distinct STRING protein ID with no collisions. The two currently mapped STRING IDs have no link row between them in the pinned detailed-links file, so unique_edges=0 is not itself evidence of an edge parser defect.

Related evidence: STRING 12.5 run 6af8142d-ef5b-4adb-8b57-2fd188934f5f; investigation report dated 2026-12-03; PP-14 and PP-15C plans.

## 2. Scope and non-goals

### In scope

- Support the exact alias source token Ensembl_UniProt as a candidate namespace, not as automatically trusted identity proof.
- Add an explicit verification stage before an Ensembl_UniProt candidate enters the accepted crosswalk.
- Keep exact accession equality and exact taxon 9606 enforcement.
- Preserve one-to-one cardinality in both directions:
  - one cohort accession must resolve to exactly one distinct STRING protein ID;
  - one STRING protein ID must belong to exactly one cohort accession.
- Preserve alias-source provenance and verification evidence in the crosswalk and quality report.
- Distinguish aliases absent from the raw source from aliases present but excluded by source policy.
- Re-run only the bounded 10-protein STRING 12.5 cohort after implementation, CI, and explicit live-validation approval.

### Non-goals

- Do not modify PP-15C, UniProt canonical accession resolution, original accession values, or protein UUIDs.
- Do not create a second protein registry or write competing rows to protein_id_mappings; PP-14 continues to publish a run-scoped crosswalk artifact.
- Do not infer identity from gene symbols, protein names, sequence similarity, or fuzzy matching.
- Do not blanket-accept Ensembl_UniProt or UniProt_ID aliases.
- Do not add _HUMAN suffix stripping in this task. The two already-mapped UniProt_AC aliases are sufficient for the current cohort; suffix normalization requires a separate policy and evidence.
- Do not change STRING release 12.5, taxon 9606, induced-subgraph semantics, or confidence threshold 700.
- Do not run an unbounded/full-human crawl.
- Do not require unique_edges > 0 as a mapping acceptance criterion; biological edge presence is a separate outcome.

## 3. Critical identity-verification design gate

STRING's get_string_ids API is documented as an identifier-mapping endpoint that resolves common names, synonyms, and UniProt identifiers to STRING IDs. It may be used as STRING-side corroboration, but it must not be described as independent proof when it is merely repeating STRING's own identifier resolution. Its documented best-match behavior also means its response alone does not prove complete candidate cardinality.

Before implementation, complete a small evidence spike for all 10 cohort accessions and their 10 candidate STRING protein IDs. The spike must inspect the actual response schemas and establish whether an independent exact cross-reference can be obtained.

### Preferred verification path to investigate

1. Start with the exact Ensembl protein stable ID represented by the STRING ID (remove only the taxon prefix, e.g. 9606. from 9606.ENSP...).
2. Retrieve the corresponding UniProtKB record for the already PP-15C-verified primary accession.
3. Inspect the record's explicit Ensembl cross-reference fields and determine whether an exact Ensembl protein stable ID is present. Do not infer it from gene symbols, protein names, or gene-level references.
4. If the UniProtKB record does not expose an exact Ensembl protein cross-reference, investigate the Ensembl REST xrefs endpoint for the candidate protein stable ID and verify whether it returns an exact UniProtKB accession. Record that this may share provenance with STRING's Ensembl-derived alias; do not automatically call it independent without assessing data lineage.
5. Query the version-pinned STRING 12.5 get_string_ids endpoint for corroboration only. Record exact input, returned STRING ID, taxon, preferred name, and annotation. A disagreement, missing result, or multiple candidate evidence outcomes must fail closed; do not let the API's best-match result bypass the local bulk-file cardinality guard.

### Verification decision

- Accept an Ensembl_UniProt candidate only when the evidence spike demonstrates a deterministic, exact accession ↔ Ensembl protein stable ID relationship, taxon 9606, and an unambiguous candidate STRING ID.
- Prefer a direct exact UniProtKB-to-Ensembl protein cross-reference as the independent identity check if the actual payload supports it.
- If only STRING's own get_string_ids resolver or the same Ensembl alias import can be shown, treat that as corroboration, not independent verification. Stop and revise the design rather than silently lowering the verification standard.
- If a candidate cannot be independently verified, retain it as unresolved with a specific reason such as IDENTITY_NOT_VERIFIED.
- API/network failures are technical verification failures, not evidence of biological absence. They must not be persisted as a genuine unresolved biological mapping or as a completed successful cohort validation.
- Do not begin implementation until the evidence spike documents a viable verification source and its exact response fields.

## 4. Step-by-step implementation and to-do

### Step 1 — Evidence spike and policy confirmation

- [ ] Reproduce the 10 accession → 10 STRING protein candidate pairs from the exact STRING 12.5 aliases file checksum recorded in the PP-14 run manifest.
- [ ] Capture all matching raw alias rows and source tokens; retain exact-field matching, not substring matching.
- [ ] Inspect UniProtKB REST payloads for all 10 primary accessions and document whether each contains an exact Ensembl protein cross-reference.
- [ ] Inspect Ensembl REST xrefs responses for the 10 candidate Ensembl protein stable IDs where needed; record the database/source and whether it is independent or shares Ensembl alias provenance.
- [ ] Inspect the version-pinned STRING 12.5 get_string_ids response for all 10 accessions as corroboration; record its best-match limitations.
- [ ] Verify taxonomy 9606 and exact identifier cardinality for each source; do not infer taxon from the cohort alone.
- [ ] Publish a per-accession evidence matrix with candidate ID, source namespace, independent evidence source, exact matched identifier, taxon, cardinality, and decision.
- [ ] Stop without code changes if no genuinely independent exact verification source is available for the Ensembl_UniProt candidates.

### Step 2 — Implement exact namespace parsing and verification

- [ ] Extend iter_uniprot_aliases to accept only the explicitly approved source tokens: current UniProt_AC / UniProt_ID behavior plus exact Ensembl_UniProt token matching after safe case/whitespace normalization. Do not use broad substring matching for the new namespace.
- [ ] Preserve the original source token exactly in alias_sources provenance.
- [ ] Keep accession matching exact after trimming only surrounding whitespace; do not rewrite accessions or strip species suffixes.
- [ ] Separate raw alias presence, policy-eligible alias candidates, verified candidates, and rejected candidates in the crosswalk.
- [ ] Add the independent identity-verification adapter selected by Step 1. Validate its response schema, exact accession and Ensembl protein ID, organism/taxon, and response provenance.
- [ ] Treat STRING get_string_ids as optional corroboration only; persist its result separately from independent verification evidence.
- [ ] Keep the existing inverse-cardinality guard in build_crosswalk unchanged in meaning. Multiple STRING IDs for one accession or one STRING ID claimed by multiple cohort accessions must remain ambiguous and must never enter the resolved graph map.
- [ ] Ensure duplicate rows for the same accession, STRING ID, and alias source do not create false ambiguity; preserve all distinct source tokens.
- [ ] Introduce distinct stable reason codes:
  - NO_STRING_ALIAS: no exact cohort accession row exists in the raw aliases source;
  - ALIAS_NAMESPACE_FILTERED: an exact row exists but its source is not enabled by policy;
  - IDENTITY_NOT_VERIFIED: a candidate exists but lacks exact independent verification;
  - IDENTITY_VERIFICATION_FAILED: the verification service failed technically; run must fail closed rather than report a successful biological unresolved result;
  - AMBIGUOUS_STRING_ALIAS: cardinality is not one-to-one;
  - TAXONOMY_MISMATCH: authoritative evidence is not taxon 9606.
- [ ] Keep source acquisition, raw artifacts, immutable crosswalk publication, and UUID mapping ownership consistent with PP-14 / PP-16 contracts. No database migration is expected; justify any schema change before proposing one.

### Step 3 — Provenance, quality report, and operational behavior

- [ ] Extend each crosswalk row with alias source(s), verification status, verification source, verified accession, verified Ensembl protein ID, verified taxon, verification timestamp, and a stable reason code.
- [ ] Keep raw STRING alias files unchanged and immutable; the new crosswalk is a derived artifact with a new schema version if its structure changes.
- [ ] Publish separate counts for raw exact alias presence, source-policy filtered rows, verified mappings, identity-not-verified candidates, ambiguous candidates, taxonomy mismatches, and technical verification failures.
- [ ] Include the exact STRING release, aliases checksum, verification endpoint/version, request parameters, retrieved-at timestamp, and source response checksum or bounded response evidence in provenance.
- [ ] Apply bounded timeout, retry/backoff, concurrency, rate-limit handling, and explicit caller identity to external requests.
- [ ] Never turn timeout/HTTP/JSON/schema errors into zero candidates or a successful unresolved mapping.
- [ ] Ensure a failed verification leaves the prior successful run/artifacts immutable and marks the current run failed/incomplete according to PP-16 conventions.
- [ ] Update known limitations to distinguish STRING functional association from physical binding and to describe the verified alias namespaces.

### Step 4 — Regression and integration tests

- [ ] Exact Ensembl_UniProt source token is recognized; near-match or unrelated source tokens are rejected.
- [ ] Exact accession match only; substring, case mutation, gene-symbol, and fuzzy matches do not resolve.
- [ ] Direct UniProtKB cross-reference to the exact Ensembl protein ID is accepted only with taxon 9606.
- [ ] Missing, mismatching, or ambiguous cross-reference evidence is rejected safely.
- [ ] STRING REST corroboration agrees with the expected candidate; disagreement does not override independent evidence or cardinality guards.
- [ ] REST timeout, 429, 5xx, 404, malformed JSON, incomplete schema, and taxonomy mismatch follow distinct fail-closed outcomes.
- [ ] One accession mapping to multiple STRING IDs remains ambiguous.
- [ ] Multiple accessions mapping to one STRING ID remain ambiguous.
- [ ] Duplicate alias rows and multiple allowed alias source rows for the same exact candidate are handled deterministically.
- [ ] Existing UniProt_AC and UniProt_ID mappings remain unchanged.
- [ ] Crosswalk records preserve original accession, internal UUID, source alias token, and verification provenance.
- [ ] No protein rows, protein UUIDs, original accessions, or persistent UniProt mapping rows are modified.
- [ ] Unit tests, integration tests, lint, format, type checks, and CLI smoke tests pass.

### Step 5 — Bounded live validation

- [ ] Run only after implementation review and CI pass.
- [ ] Use the same PP-12A cohort snapshot of 10 human proteins, STRING release 12.5, taxon 9606, and confidence threshold 700.
- [ ] Capture exact source checksums, per-accession raw alias rows, verification evidence, crosswalk artifact, quality report, and dataset-run/job IDs.
- [ ] Verify mapped=10, unresolved=0, ambiguous=0 only if all 10 pass independent identity verification and both cardinality guards.
- [ ] Verify all 10 internal protein UUIDs and original UniProt accessions remain unchanged.
- [ ] Verify no new persistent protein_id_mappings are written by PP-14.
- [ ] Inspect the induced subgraph and interaction counts. Do not fail mapping acceptance solely because unique_edges or accepted interactions are zero.
- [ ] Validate MinIO readback checksums, manifest references, quality report counts, and same-run idempotency.
- [ ] Do not run a full-human STRING crawl as part of this task.

## 5. Deliverables

- Evidence-spike report documenting whether a genuinely independent identity verification path exists for all 10 Ensembl_UniProt candidates.
- Updated STRING alias parser and verification adapter, only if Step 1 passes the decision gate.
- Versioned crosswalk artifact with raw alias provenance, independent verification evidence, taxonomy, cardinality status, and stable reason codes.
- Quality report with alias-presence, namespace-filter, verification, ambiguity, taxonomy, and edge-quality metrics.
- Regression/integration tests and operational documentation.
- Bounded live STRING 12.5 acceptance record for the same 10-protein cohort.

## 6. Acceptance criteria

- [ ] No Ensembl_UniProt candidate is accepted solely because it appears in the STRING aliases file.
- [ ] Independent exact evidence links each accepted UniProt primary accession to the exact Ensembl protein stable ID represented by the STRING protein ID.
- [ ] All accepted evidence confirms Homo sapiens taxonomy 9606.
- [ ] Exact alias matching and one-to-one cardinality are preserved in both directions.
- [ ] Ambiguous, conflicting, missing, and technically unverifiable mappings fail closed with distinct reason codes/statuses.
- [ ] STRING REST get_string_ids is not used as the sole independent verification source.
- [ ] Original accession, protein UUID, and existing PP-15 mappings remain unchanged.
- [ ] Crosswalk and quality artifacts preserve source namespace and verification provenance.
- [ ] Tests, lint, format, type checks, CLI smoke, PostgreSQL/MinIO integration, and bounded live validation pass.
- [ ] The 10-protein run is reproducible and idempotent; no full-human crawl is performed.

## 7. Risks and safeguards

- **Correlated data provenance:** STRING Ensembl_UniProt aliases and Ensembl REST xrefs may derive from the same Ensembl cross-reference pipeline. Do not call them independent without examining provenance. Prefer a direct UniProtKB record cross-reference to the exact Ensembl protein ID where present.
- **Best-match resolver behavior:** STRING get_string_ids returns mapping results intended to identify STRING IDs and may choose a best match. It cannot replace the complete alias-file scan or inverse cardinality guard.
- **Cross-reference incompleteness:** some UniProtKB records may not expose an Ensembl protein xref. Missing evidence must remain unverified; do not substitute gene symbols or protein names.
- **Namespace drift:** match the exact Ensembl_UniProt source token and keep raw source provenance.
- **Taxonomy drift:** validate authoritative taxon 9606 for every accepted candidate.
- **False ambiguity or silent collision:** preserve both forward and inverse one-to-one guards.
- **API outage:** fail closed and preserve prior successful artifacts; do not classify infrastructure failure as biological absence.
- **Edge scarcity:** zero induced-subgraph edges may be biologically correct and is not a mapping correctness failure.

## 8. External references

- STRING API documentation: https://string-db.org/help/api/ (identifier mapping endpoint and version-specific API guidance).
- STRING FAQ: https://string-db.org/help/faq/ (bulk alias file schema and identifier mapping guidance).
- Ensembl REST xrefs documentation: https://rest.ensembl.org/documentation/info/xref_id (external cross-reference lookup; provenance correlation must be assessed).
- UniProt REST documentation: https://www.uniprot.org/api-documentation (inspect actual UniProtKB record cross-reference fields during Step 1).

## 9. Completion notes

Record the approved identity-verification source and exact response fields; per-accession evidence; STRING release and alias checksum; source/endpoint versions; taxonomy; candidate cardinality; reason-code counts; code PR and commit; CI run; bounded live command and exit code; dataset-run/job IDs; artifact URIs and checksums; UUID/original-accession integrity checks; and MinIO/idempotency results.

If Step 1 cannot establish independent exact identity evidence, stop and record the blocker. Do not implement a permissive alias filter as a fallback.
