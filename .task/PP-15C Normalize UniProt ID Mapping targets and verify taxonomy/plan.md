# PP-15C — Normalize UniProt ID Mapping targets and verify taxonomy

## 1. Objective

Fix the UniProt accession-resolution parser so it handles both documented/observed ID Mapping target representations: structured objects and plain accession strings. Preserve the existing strict taxonomy and canonical-accession policy by resolving string targets through UniProtKB REST before classification.

Evidence motivating this plan:
- After PP-15B was merged, a live `uniprot-resolve --refresh-cache` run returned `result_source=live`, `cache_hits=0`, and a new UniProt job ID, but chunk 0 remained `unresolved=2`.
- A separate fresh ID Mapping job (`vLMldhPwLO`) returned a target in the shape `{"from":"A0A024R161","to":"A0A024R161"}`, where `to` is a string rather than an object.
- Current `map_accessions()` filters targets to dictionaries, while `classify_resolution()` requires `organism.taxonId`. This drops string targets before taxonomy can be verified.
- The single observed API result proves this parser incompatibility for at least one accession; it does not establish that all 10 cohort accessions have valid replacements.

## 2. Scope and non-goals

- Normalize string and object target payloads into one internal representation.
- Resolve string targets through UniProtKB REST to obtain authoritative primary accession and organism taxonomy.
- Keep the current target taxonomy requirement (Homo sapiens taxon ID `9606`), canonical accession rules, candidate cardinality rules, and cross-chunk collision reconciliation.
- Extend PP-15B cache snapshots so normalized metadata and its provenance can be reused safely.
- Add regression coverage for both target shapes and failure cases.

Non-goals:
- Do not infer identity from gene symbols, protein names, STRING aliases, or sequence similarity.
- Do not relax taxonomy, one-to-one ownership, canonical accession, or ambiguity rules.
- Do not rewrite original PP-12A accessions or modify existing `uniprot` source mappings.
- Do not delete/recreate protein records, change UUID ownership, or reset database data.
- No database migration unless implementation review proves existing evidence columns cannot preserve the required provenance. Prefer no migration.
- Do not claim that all 10 accessions are resolvable based on the one observed string target.

## 3. Step-by-step implementation

### Step 1 — Inspect and model target variants

- [x] Confirm the exact UniProt ID Mapping response schemas currently observed/supported by the client.
- [x] Introduce a typed internal target representation that can be built from either:
  - a string target, interpreted as a UniProt accession;
  - an object target containing accession and optional organism metadata.
- [x] Validate target strings (non-empty, trimmed, valid accession syntax) before lookup; malformed values must not become empty candidates.
- [x] Preserve the raw response shape and original target value in evidence for auditability.
- [x] Keep the source `from` accession associated with every normalized target; do not cross-assign metadata between source rows.

### Step 2 — Resolve taxonomy for string targets

- [x] For string targets, query UniProtKB REST using the returned target accession (not the original source accession unless they are equal).
- [x] Extract `primaryAccession` and `organism.taxonId` from the authoritative UniProtKB response.
- [x] Normalize the target to the canonical primary accession while preserving the exact returned target accession as evidence.
- [x] For object targets, preserve the current fast path when required fields are present; if taxonomy is missing, use the same UniProtKB REST metadata lookup rather than silently accepting it.
- [x] Verify taxonomy against the configured expected taxon ID (`9606` for the current human cohort); only matching records can become accepted candidates.
- [x] Treat a successfully retrieved record with a different taxon ID as a policy rejection, not as an API outage.
- [x] Treat timeout, HTTP/API failure, 404 for a target returned by ID Mapping, malformed JSON, missing primary accession, or missing taxonomy as incomplete metadata resolution. Fail the selected chunk before any database writes; do not persist these cases as `unresolved`.
- [x] Bound request concurrency/rate and use retry/backoff consistent with existing UniProt client settings. Avoid an unbounded request per target.
- [x] Deduplicate metadata lookups by target accession within a chunk and retain deterministic output ordering.

### Step 3 — Cache and provenance

- [x] Extend the PP-15B cache schema/version to store raw ID Mapping targets and normalized target metadata separately.
- [x] Store, per source accession and target: raw target value/type, target accession, primary accession, organism taxon ID, lookup timestamp, lookup source, and lookup outcome.
- [x] Store the ID Mapping job ID, source release, retrieval timestamp, requested chunk accessions, and service failure evidence alongside the normalized results.
- [x] Validate cache schema and exact requested accession membership before reuse; a cache without complete taxonomy evidence for a string target is not authoritative.
- [x] On `--refresh-cache`, refresh both the ID Mapping result and any required target metadata; do not reuse stale/missing metadata as if freshly verified.
- [x] Preserve PP-15B atomic-write behavior. A failed ID Mapping or metadata lookup must leave the prior active cache snapshot intact and write diagnostic evidence separately.
- [x] Keep default cache-hit behavior unchanged when the snapshot is complete and valid.
- [x] Report cache/live provenance, ID Mapping job ID, and metadata lookup counts/failures in the CLI summary without exposing secrets.

### Step 4 — Classification and reconciliation

- [x] Feed only normalized target records with verified primary accession and taxonomy into the existing classification policy.
- [x] Preserve existing behavior for zero candidates, multiple valid candidates, taxonomy mismatch, duplicate targets, and cross-source/cross-chunk candidate ownership.
- [x] Do not convert metadata lookup failures into zero candidates or `unmapped_or_deleted_without_verified_replacement`.
- [x] Preserve original accession, source namespace, source version, and existing protein UUID associations.
- [x] Ensure the run is idempotent: replaying an identical validated snapshot must not create duplicate mappings or mutate unrelated records.

### Step 5 — Regression tests

- [x] String target resolves through UniProtKB REST and becomes a candidate only after taxonomy verification.
- [x] Object target with valid taxonomy follows the existing fast path and retains current behavior.
- [x] Object target missing taxonomy uses metadata lookup and is not accepted without verification.
- [x] Canonical primary accession is used for matching while raw target accession remains in evidence.
- [x] Expected taxonomy `9606` is accepted; a different taxonomy is rejected by policy.
- [x] Missing taxonomy, malformed JSON, missing primary accession, timeout, HTTP error, and 404 after an ID Mapping target all fail safely before DB writes.
- [x] Multiple string targets are looked up deterministically with duplicate lookup suppression.
- [x] Duplicate targets and multiple candidate outcomes retain existing ambiguity/cardinality behavior.
- [x] Cross-chunk candidate collision reconciliation remains unchanged.
- [x] Cache hit reuses complete normalized evidence without network calls.
- [x] Refresh bypasses the old snapshot and refreshes target metadata; a failed refresh preserves the previous active snapshot.
- [x] Malformed/incomplete normalized cache evidence is rejected, never treated as an empty mapping.
- [x] CLI summary exposes mapping source, job ID, metadata lookup counts, and failure state.
- [x] Original accession and UUID preservation plus idempotent reruns remain covered.

### Step 6 — Live validation

- [ ] Use the existing 10-protein cohort and run chunk 0 first with `--refresh-cache`; do not start all chunks concurrently.
- [ ] Capture command, stdout, stderr, exit code, ID Mapping job ID, returned target shapes, UniProtKB lookup responses, source release, and cache metadata.
- [ ] Verify each returned string target is enriched with a primary accession and taxon ID before it can be classified.
- [ ] If chunk 0 succeeds technically, run chunks 1–4 sequentially, stopping on any API/metadata failure or unexpected outcome.
- [ ] Query all 10 `uniprot_secondary` rows and inspect original accession, status, canonical accession, candidates, reason, source version, and evidence.
- [ ] Verify all 10 original `uniprot` rows and their protein UUIDs are unchanged.
- [ ] Check cross-chunk candidate collisions and ensure conflicting ownership is marked ambiguous, not silently assigned.
- [ ] Repeat without `--refresh-cache` and confirm a complete cache hit with no DB changes.
- [ ] Only after all 10 outcomes are reviewed and accepted, rerun `uniprot-go`, then the bounded PP-14 STRING 12.5 crawl.

Suggested first live command after implementation and CI review:

```bash
uv run --locked protein3d uniprot-resolve \
  --sample-limit 10 \
  --chunk-size 2 \
  --chunk-index 0 \
  --refresh-cache
```

Do not run GO ingestion or STRING crawl while the cohort mapping outcomes remain incomplete or unreconciled.

## 4. Acceptance criteria

- [ ] Both string and object target variants are parsed without dropping valid target data.
- [ ] No candidate is accepted without authoritative canonical accession and verified expected taxonomy.
- [ ] A taxonomy mismatch is rejected by policy; metadata/API failures fail the chunk and cannot be persisted as genuine unresolved mappings.
- [ ] Cache snapshots retain raw response and normalized metadata provenance and are validated before reuse.
- [ ] Failed refreshes preserve the previous active cache and do not write partial DB outcomes.
- [ ] Existing chunk slicing, strict candidate/cardinality rules, cross-chunk collision handling, and UUID ownership remain unchanged.
- [x] Unit, integration, type-check, lint, format, and CLI smoke tests pass in CI (run `47019374488`).
- [ ] Live results for all 10 cohort accessions are inspectable and reproducible.
- [ ] All original `uniprot` mapping rows and protein UUIDs remain unchanged.
- [ ] GO ingestion and STRING crawl are run only after the full cohort has been reviewed and accepted.

## 5. Risks and safeguards

- **UniProt target schema variation:** normalize explicitly and test both string and object variants; preserve raw payloads for diagnosis.
- **Taxonomy cannot be established:** fail safely before DB writes; never infer human taxonomy from cohort membership or source metadata.
- **Metadata endpoint instability:** bounded retries and chunk-level failure; keep previous active cache intact.
- **Stale metadata cache:** include schema version, target accession, source release, retrieval time, and validation status; refresh metadata when explicitly refreshing the chunk.
- **False unresolved classification:** distinguish true no-target outcomes from targets that could not be enriched or validated.
- **Candidate collisions:** keep the existing global reconciliation across persisted chunks and preserve ambiguous outcomes.
- **Data integrity:** do not mutate original source accession values, source namespace, or protein UUID associations.

## 6. Completion notes

Implementation is on branch `feat/pp15c-uniprot-target-normalization`, PR [#48](https://github.com/kakashianh/labs/pull/48), code commit `efd021b42c6beb54065ff7e87726cf2621e820c9`. Both ID Mapping target shapes are normalized; string/missing-taxonomy targets are enriched through UniProtKB REST; normalized evidence is stored in cache schema v3. Metadata lookup failures and service `failedIds` are recorded in sidecars while preserving the previous active cache and aborting before database writes. Regression tests cover target variants, taxonomy policy, canonical accession evidence, metadata failures, duplicate/candidate cardinality, cache reuse/refresh, and UUID preservation. GitHub Actions run [47019374488](https://github.com/kakashianh/labs/actions/runs/47019374488) passed Ruff lint, Ruff format, Mypy, unit tests, PostgreSQL integration tests, package/CLI smoke checks, and Docker Compose validation. Live cohort validation remains pending.

Record implementation PR/commit and CI run; exact commands and exit codes; ID Mapping job IDs; raw target variants; UniProtKB metadata lookup outcomes; release and cache snapshot metadata; per-accession final classification; database before/after counts; cross-chunk collision results; and UUID-integrity query results.

Keep three outcomes distinct in logs and persistence:
1. genuine ID Mapping no-target result;
2. valid target rejected by strict biological policy (for example, taxonomy mismatch);
3. incomplete target metadata/API failure.

Do not report a technical API/metadata failure as biological absence or a verified unresolved accession.
