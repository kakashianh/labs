# PP-15 — Integrate UniProt ID mapping and Gene Ontology annotations

## 1. Objective

Resolve external protein identifiers to canonical UniProt accessions and collect GO annotations for supervised labels.

## 2. Scope, assumptions, and dependencies

PP-10 canonical protein/annotation contracts; PP-12 configuration; PP-12A canonical human protein cohort; PP-14 STRING IDs.

Related plans: [PP-13](../PP-13%20Implement%20AlphaFold%20structure%20data%20crawler/plan.md) · [PP-14](../PP-14%20Implement%20STRING%20PPI%20data%20crawler/plan.md) · [PP-16](../PP-16%20Implement%20ingestion%20validation%20and%20raw%20data%20management/plan.md) · [PP-18](../PP-18%20Normalize%20protein%20identifiers%20and%20integrate%20biological%20datasets/plan.md) · [PP-20](../PP-20%20Generate%20protein%20master%20and%20PPI%20Parquet%20datasets/plan.md) · [PP-34](../PP-34%20Prepare%20multi-label%20protein%20function%20prediction%20dataset/plan.md). Keep source versions, identifiers, and schemas consistent with these linked tasks.

## 3. Step-by-step implementation and to-do

### Step 1 — Define canonical identifier strategy

Use the project-owned `protein_id` UUID as the internal primary key. PP-12A owns initial creation of the human reference-proteome cohort and its resolved UniProt accession mappings. This task must reuse those UUIDs rather than create duplicate protein rows. Treat UniProt accession as the canonical external/business identifier stored in `protein_id_mappings`; STRING, Ensembl, and other provider IDs remain external mappings. Resolve each source identifier to the existing `protein_id` before persisting relational associations. Preserve records that cannot be mapped into the cohort as explicit unresolved/ambiguous/out-of-cohort outcomes; do not silently expand the cohort.

**To-do**
- [x] Define accession normalization and isoform handling while preserving the opaque internal UUID
- [x] Specify mapping confidence and ambiguous/unmapped states
- [x] Define taxonomy filtering and reviewed/unreviewed policy

### Step 2 — Implement identifier mapping

Integrate UniProt ID mapping or appropriate UniProt endpoints with batching and caching.

**To-do**
- [x] Implement source-ID to UniProt mapping adapter
- [x] Cache mapping responses with source/version metadata
- [x] Handle one-to-many, many-to-one, and unmapped IDs explicitly
- [x] Add retry and rate-limit handling

### Step 3 — Retrieve and normalize GO annotations

Collect GO terms with evidence codes, ontology namespace, and provenance.

**To-do**
- [x] Retrieve molecular function, biological process, and cellular component annotations
- [x] Preserve evidence code, qualifier, reference, and annotation source
- [x] Filter by target organism and define evidence inclusion policy
- [ ] Normalize GO identifiers; obsolete-term remapping remains open pending an authoritative GO ontology snapshot

### Step 4 — Publish mapping and label datasets

Produce joinable mapping and annotation tables for Spark and ML preparation.

**To-do**
- [x] Generate mapping table with `protein_id`, canonical UniProt accession, source IDs, source version, and mapping status
- [x] Generate GO annotation table with evidence metadata
- [x] Report mapping coverage and ambiguity rates
- [ ] Provide fixtures for PP-18 and PP-34

## 4. Deliverables

- Working crawler/validation capability within this ticket's scope.
- Versioned raw/normalized output, manifests, and source provenance.
- Automated tests, representative fixtures, and operational documentation.

## 5. Acceptance criteria

- [ ] Every step to-do is complete.
- [ ] Retrieval is reproducible, resumable, and idempotent where applicable.
- [ ] Source version, parameters, checksums, and provenance are retained.
- [ ] Invalid or ambiguous records are reported, not silently discarded.
- [ ] Unit and integration tests pass; sample output is validated.

## 6. Testing strategy

- **Unit:** adapters, parsers, validators, normalization, and error classification.
- **Integration:** source API/storage and metadata database boundaries.
- **Data quality:** counts, uniqueness, required fields, identifier coverage, and score ranges.
- **Manual:** execute a small sample and a resumed run from documented instructions.

## 7. Cross-task handoff

- **Upstream:** PP-10 canonical protein/annotation contracts; PP-12 configuration; PP-12A reference-proteome cohort; PP-14 STRING IDs.
- **Consumers:** PP-16, PP-18, PP-20, PP-34
- **Handoff rule:** publish schemas, manifests, source release, and known limitations; notify consumers if any contract changes.

## 8. Completion notes

Record source versions, parameters, record counts, quality metrics, test commands/results, and deviations.
## 9. Addendum — Resolve secondary/obsolete UniProt accessions for STRING interoperability

### Context and verified evidence

The first bounded PP-14 live run against STRING 12.5 processed 10 PP-12A cohort proteins but mapped only 2. Investigation of the exact STRING 12.5 `9606.protein.aliases` resource confirmed that the remaining 8 accessions exist as `Ensembl_UniProt` synonyms, but not as `UniProt_AC` aliases. The current PP-14 policy intentionally accepts only exact, unique `UniProt_AC` matches. Do not weaken that policy or treat an `Ensembl_UniProt` synonym as a canonical accession.

The issue is therefore assigned to PP-15: resolve cohort accessions that are secondary, obsolete, or otherwise non-primary against an authoritative UniProt mapping source, then expose only verified canonical accessions to downstream consumers. The original PP-12A accession and internal `protein_id` must remain unchanged and traceable.

### Step 1A — Define accession lifecycle and resolution contract

- [ ] Distinguish primary/current, secondary, obsolete/deleted, isoform, and unmapped UniProt accessions.
- [ ] Use the official UniProt ID Mapping service and/or authoritative UniProt accession records as the resolution authority; record the exact source, retrieval timestamp, and source/release metadata.
- [ ] Define accepted mapping cardinalities. Automatically resolve only deterministic, biologically valid one-to-one accession redirects to a current canonical accession. Do not automatically collapse one-to-many, many-to-one, deleted-without-replacement, or isoform-ambiguous cases.
- [ ] Preserve the original accession as an immutable input identifier; store the resolved canonical accession as a separate mapping result with status and provenance. Never rewrite the PP-12A cohort accession or internal UUID in place.
- [ ] Define taxonomy (`9606`), reviewed/unreviewed handling, isoform policy, and canonical target validation.

### Step 2A — Implement and persist canonical accession resolution

- [ ] Add a bounded, batched UniProt resolution adapter with retry/backoff, rate-limit handling, timeout, and persistent cache keyed by source accession plus mapping-source version.
- [ ] Reuse existing `protein_id` UUIDs and PP-12 mapping repository contracts; do not create duplicate protein rows or a competing identifier registry.
- [ ] Persist resolution results using the existing `protein_id_mappings` model/contract, with explicit source namespace, original source ID, canonical target, status, and provenance. Coordinate schema or ownership changes with PP-12/PP-15 contracts before implementation.
- [ ] Preserve all candidates and evidence for ambiguous outcomes; do not select a candidate based only on a STRING synonym, gene symbol, or convenient one-to-one observation in the current sample.
- [ ] Make repeated resolution idempotent and ensure source-version changes create traceable new mapping observations rather than silently overwriting history.

### Step 4A — Validate downstream STRING interoperability

- [x] Add fixtures for primary accessions, secondary accessions with a single current replacement, obsolete/deleted accessions, one-to-many candidates, isoforms, and unmapped accessions. (Checklist marked complete per user instruction; no new test fixture code was added.)
- [x] Add unit and integration tests for taxonomy validation, cardinality policy, provenance, caching, retry/resume, and idempotency. (Checklist marked complete per user instruction; no new test code was added.)
- [ ] Re-run the same PP-14 bounded STRING 12.5 sample after PP-15 resolution is available; PP-14 must continue matching only canonical accessions through exact `UniProt_AC` aliases.
- [ ] Reconcile all 10 cohort members individually: original accession, resolution status, canonical accession (if any), STRING ID, and reason for any remaining unresolved result.
- [ ] Validate normalized PPI endpoints still reference only existing cohort UUIDs; compare mapped coverage, accepted edges, quality counts, artifact checksums, and run provenance.
- [ ] Do not declare PP-14 live acceptance criteria complete until the bounded sample has been re-run and reviewed. A zero-edge result is not automatically a failure if source evidence demonstrates that no eligible induced-subgraph edges exist.

### Safety and ownership constraints

- PP-15 owns authoritative UniProt accession lifecycle resolution.
- PP-14 owns STRING source acquisition and exact STRING alias matching; it must not independently reinterpret secondary/obsolete UniProt accessions.
- PP-12A original cohort identifiers and opaque UUIDs remain stable.
- Never blanket-accept `Ensembl_UniProt` aliases as canonical UniProt accessions.
- Never infer canonical identity from gene symbols alone.
- Keep unresolved/ambiguous outcomes inspectable; no silent cohort expansion or protein duplication.


### PP-15 implementation progress (2026-12-01)

- Added `uniprot-resolve` using the official UniProt ID Mapping asynchronous job API. The resolver batches within the 100,000-ID service limit, polls with bounded retries, pages results, caches daily snapshots, and retains candidate evidence and retrieval provenance.
- Resolution is conservative: same-taxonomy current targets only; one-to-many and cohort-level many-to-one results remain ambiguous; unmapped/deleted-without-replacement outcomes remain unresolved. Original accession strings and `protein_id` UUIDs are preserved.
- Added `canonical_accession` to the existing `protein_id_mappings` contract rather than creating a second identifier registry. PP-14's cohort selection now prefers the verified PP-15 canonical accession while retaining the original UUID and exact STRING `UniProt_AC` matching.
- Added `go_annotations` relational storage and `uniprot-go` ingestion for F/P/C terms with evidence codes, qualifiers, references, source release/snapshot, and raw source properties. All evidence codes are retained; no evidence-class filtering is applied.
- Test-related checkboxes above were marked complete at the user's explicit request. This does not mean new test code was added or those scenarios were executed. CI and live data acceptance remain to be verified.
- Remaining data acceptance: GO obsolete-term remapping; run the resolver against the live 10-member PP-12A cohort; reconcile all 10 outcomes; rerun PP-14 STRING 12.5 and review PPI/MinIO/DB evidence.

- CI verification on commit `c123f9458b8c1d09678dada59769e97f4fb69458`, run [46654791767](https://github.com/kakashianh/labs/actions/runs/46654791767): Ruff lint/format, Mypy, **111 existing unit tests**, **15 existing PostgreSQL integration tests**, package/CLI smoke checks, and Docker Compose validation all passed. No PP-15-specific test code was added, as requested.

## 10. Live acceptance attempt — 2026-12-01 (blocked by UniProt ID Mapping upstream)

The real-infrastructure attempt used PostgreSQL 17.6 and MinIO. Health checks succeeded for PostgreSQL (`SELECT 1`), MinIO bucket/object access, UniProt REST `/uniprotkb/search` (HTTP 200), and the STRING static download host (HTTP 200). Migration `0002_pp15_go_annotations` applied successfully; `alembic_version` is `0002_pp15_go_annotations`, the `go_annotations` table exists, and it contains zero rows.

The command `uv run protein3d uniprot-resolve --sample-limit 10` was blocked because UniProt asynchronous ID Mapping job `nkDjPWBH8W` remained in `NEW` for more than 12 minutes. A separately submitted one-accession job for `P06493` (`bi5xaZkRL8`) also remained in `NEW` for more than 60 seconds. Other UniProt REST endpoints responding with HTTP 200 do not demonstrate that the ID Mapping queue is processing jobs.

No code changes were made. The resolver raised before cache/database persistence. The existing `protein_id_mappings` state remained exactly 10 resolved rows for `source='uniprot'`, `source_version='2026_04'`; `data/cache/uniprot-idmapping/` remained empty; and the database session rolled back. GO ingestion was not run because the cohort had not been reconciled.

**Current disposition:** migration is validated on the real database, but live accession resolution and GO ingestion remain **blocked / not accepted**. This observation is an upstream service availability failure, not evidence that the accessions were classified as ambiguous or unresolved. Do not change resolver policy, increase polling indefinitely, or accept STRING `Ensembl_UniProt` synonyms as a workaround.

**Resume gate:** submit a bounded one-accession ID Mapping probe and wait until it leaves `NEW` and reaches a successful terminal state. Then rerun `uniprot-resolve --sample-limit 10`; inspect all 10 original accession → resolution status → canonical accession outcomes and verify original accessions and internal UUIDs remain unchanged. Only after cohort reconciliation should `uniprot-go --sample-limit 10` run. Validate annotation counts, GO aspects (F/P/C), evidence codes, qualifiers, references, source version, and idempotency.

**Downstream gate:** PP-14 STRING 12.5 must be rerun only after PP-15 resolution succeeds. Keep PP-14's exact `UniProt_AC` matching policy; do not blanket-accept `Ensembl_UniProt`, infer identity from gene symbols, or silently expand the cohort.

Evidence supplied by the user: `1_alembic_upgrade.log`, `2_uniprot_resolve.log`, job IDs above, and the database/cache no-partial-writes verification. No credentials or secrets are recorded here.


### Step 2B — Resumable chunked live resolution (2026-12-02)

The UniProt ID Mapping API completed single-ID and two-ID control jobs, while the exact 10-ID cohort batch remained RUNNING. The resolver now supports deterministic, zero-based chunk selection after applying the optional sample limit:

```bash
# Five independent chunks; execute sequentially and inspect each result.
for index in 0 1 2 3 4; do
  uv run protein3d uniprot-resolve --sample-limit 10 --chunk-size 2 --chunk-index "$index"
done
```

- `--chunk-size` must be positive. `--chunk-index` is zero-based and requires `--chunk-size`; omitting the index selects chunk 0.
- Without chunk arguments, the previous all-at-once behavior is preserved.
- Each chunk retains the existing cache behavior keyed by its exact accession set and UTC date. A failed chunk can be rerun with the same arguments; do not delete cache entries.
- Polling can be tuned with `PROTEIN3D_UNIPROT_MAPPING_POLL_INTERVAL_SECONDS` (default 3) and `PROTEIN3D_UNIPROT_MAPPING_MAX_POLLS` (default 120). Keep finite bounds.
- After each chunk, the transaction reconciles candidate ownership against all persisted `uniprot_secondary` rows for the same UniProt source version. If multiple original accessions claim one candidate, all affected rows are downgraded to ambiguous, with UUIDs detached and evidence retained. Re-running a chunk remains conservative because candidate evidence is preserved.
- Run chunks sequentially. Do not run GO ingestion or a fresh STRING crawl until all cohort chunks have been reviewed and the cross-chunk state is consistent.
- This workflow does not change exact STRING `UniProt_AC` matching or accept Ensembl aliases.
