# PP-15B — Revalidate UniProt ID Mapping cache and negative results

## 1. Objective

Make live UniProt accession-resolution retries observable and controllable when a previous run cached unresolved results. A user must be able to force a fresh UniProt ID Mapping request without deleting cache files or modifying database records.

This follow-up addresses the 2026-12-02 local run where chunk 0 returned `cache_hits=2`, `unresolved=2`, `inserted=0`, and `updated=0`. That run reused the existing daily cache and did not establish whether UniProt would return a different result.

## 2. Scope and non-goals

- Add an explicit cache-refresh path to `uniprot-resolve`.
- Preserve default cache-hit behavior and deterministic chunk selection.
- Retain sufficient API response metadata to distinguish a genuine empty mapping result from an ID Mapping service-reported failed ID.
- Prevent incomplete/failed API results from being persisted as authoritative `unresolved` mappings.
- Keep existing mapping policy, schema, source namespace, cohort membership, and UUID ownership unchanged.

Non-goals:
- Do not relax one-to-one, taxonomy, or canonical accession validation.
- Do not accept STRING `Ensembl_UniProt` aliases or infer identity from gene symbols.
- Do not delete cache files, reset database rows, rewrite original PP-12A accessions, or create protein records.
- No database migration unless implementation review proves the existing mapping contract cannot represent the required provenance safely. Prefer no migration.

## 3. Step-by-step implementation

### Step 1 — CLI cache refresh control

- [x] Add `--refresh-cache` to `uniprot-resolve`.
- [x] Thread the option through the CLI into `run_accession_resolution`.
- [x] When enabled, bypass an existing cache entry and submit a new ID Mapping job for exactly the selected chunk.
- [x] Atomically replace the cache snapshot only after the API response has been completely retrieved and validated.
- [x] When disabled (default), preserve current cache-hit behavior.
- [ ] Keep `--sample-limit`, `--chunk-size`, and zero-based `--chunk-index` semantics unchanged.

### Step 2 — Preserve and classify API response completeness

- [x] Preserve `failedIds` returned by the ID Mapping status response in failure-evidence snapshots, rather than discarding it.
- [x] Validate that each requested accession belongs to exactly one response outcome: returned targets, explicit service-level failed ID, or no-target result.
- [x] Treat an accession listed in `failedIds` as an incomplete/API failure outcome, not as proof that the accession is deleted or has no replacement.
- [x] Do not persist an incomplete/API failure outcome as `unresolved`. Fail the chunk before DB writes.
- [x] A requested accession with no target and not listed in `failedIds` may be classified as `unresolved` under the existing conservative policy.
- [x] Keep source release, retrieval timestamp, requested accession list, returned targets, and failure evidence together in cache snapshots.

### Step 3 — Cache correctness and provenance

- [x] Validate cached payload structure and exact accession-set equality before using it.
- [x] Reject malformed or incomplete cache entries and fetch fresh data rather than interpreting missing fields as empty mapping results.
- [x] Record whether a result was served from cache or fetched live in command summary/log output.
- [x] Preserve deterministic cache identity for the same UTC date and exact chunk, while ensuring `--refresh-cache` replaces only that chunk's snapshot.
- [x] Write cache files atomically; never leave a partially written authoritative cache after interruption.
- [x] Do not log credentials or environment secrets.

### Step 4 — Regression tests

- [x] Default mode uses a valid cache and does not call the API client.
- [x] `--refresh-cache` bypasses a valid cache and calls the API client exactly once for the selected chunk.
- [x] A successful refresh replaces the cache payload; a failed refresh leaves the previous valid cache intact (failed-ID evidence is stored in a separate sidecar).
- [x] A malformed or incomplete cache is not treated as an authoritative empty result.
- [x] Explicit `failedIds` are not persisted as `unresolved` mappings.
- [x] Genuine no-target/no-failed-ID results remain `unresolved` with the existing reason.
- [x] Chunk slicing, cross-chunk collision reconciliation, UUID preservation, and idempotent reruns remain unchanged.
- [x] Add CLI parsing and summary-output coverage for the refresh flag and cache/live source.

### Step 5 — Live validation

- [ ] Run a fresh API probe for chunk 0 using `--sample-limit 10 --chunk-size 2 --chunk-index 0 --refresh-cache`.
- [ ] Review the job completion state, source release/snapshot, requested IDs, returned targets, and `failedIds`.
- [ ] Run chunks 1–4 sequentially with `--refresh-cache`; capture each command's stdout, stderr, and exit code.
- [ ] Query all 10 `uniprot_secondary` rows and reconcile original accession, status, canonical accession, reason, source version, and evidence.
- [ ] Verify all 10 original `uniprot` mappings and protein UUIDs remain unchanged.
- [ ] Verify repeated execution without refresh uses cache and does not change database state.
- [ ] Only after all 10 outcomes are reviewed, rerun `uniprot-go` and then the bounded PP-14 STRING 12.5 crawl.

## 4. Operational commands

Fresh chunk 0:

```bash
uv run --locked protein3d uniprot-resolve \
  --sample-limit 10 \
  --chunk-size 2 \
  --chunk-index 0 \
  --refresh-cache
```

Run all five chunks sequentially after reviewing each result:

```bash
for index in 0 1 2 3 4; do
  uv run --locked protein3d uniprot-resolve \
    --sample-limit 10 \
    --chunk-size 2 \
    --chunk-index "$index" \
    --refresh-cache || break
done
```

Do not run chunks concurrently. Stop on a non-zero exit code and inspect the log before proceeding.

## 5. Acceptance criteria

- [ ] A forced refresh demonstrably submits a new UniProt ID Mapping job even when a valid cache exists.
- [ ] Default execution still reuses a valid cache.
- [ ] Service-reported failed IDs cannot silently become authoritative unresolved mappings.
- [ ] Cache writes are atomic and failed refreshes do not destroy the previous valid snapshot.
- [x] All new and existing relevant unit/integration tests pass in CI (run `46895536331`).
- [ ] Live results for all 10 cohort accessions are inspectable and reproducible.
- [ ] Original accession values, protein UUIDs, strict taxonomy/cardinality policy, and PP-14 exact `UniProt_AC` matching remain unchanged.

## 6. Risks and safeguards

- **UniProt queue instability:** bounded polling remains in place. A forced refresh may still fail upstream; it must fail safely and preserve prior cache/database state.
- **False unresolved classification:** `failedIds` and malformed/incomplete responses must not be treated as genuine no-mapping results.
- **Cache overwrite risk:** use atomic replacement only after complete response validation.
- **Cross-chunk collision handling:** retain existing persisted-evidence reconciliation across all chunks for the same source version.
- **Data integrity:** do not mutate the original `uniprot` cohort rows or their protein UUIDs.

## 7. Completion notes

Implementation is on `feat/pp15b-uniprot-cache-revalidation`, PR [#46](https://github.com/kakashianh/labs/pull/46): explicit refresh flag, schema-versioned and validated snapshots, atomic writes, cache/live provenance, job ID reporting, and safe handling of service `failedIds`. Failed-ID responses are written to a separate evidence sidecar so an existing valid active cache is not overwritten; the chunk raises before any database write. Unit coverage includes cache hits/bypass, successful replacement, failed-refresh preservation, outcome partition validation, client failed-ID retention, atomic replacement, CLI parsing, and original UUID preservation. CI run `46895536331` passed Ruff lint, Ruff format, Mypy, unit tests, PostgreSQL integration tests, package/CLI smoke checks, and Docker Compose validation. Live UniProt validation remains pending.

Record implementation commit/PR, CI run, exact chunk commands, UniProt job IDs, release/snapshot metadata, cache hit/miss/refresh counts, per-accession outcomes, database before/after counts, and UUID-integrity query results. Keep upstream API failures distinct from genuine unresolved biological identifiers.
