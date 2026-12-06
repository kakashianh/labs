# PP-18 — Canonical joins and UUID integration

## 1. Objective

Integrate PP-17 typed staging datasets into a consistent canonical protein identity layer. Preserve the repository's existing canonical protein UUIDs, source identifiers, mapping decisions, and complete lineage so downstream tasks can consume one auditable protein representation.

PP-18 owns cross-source protein identity integration. It does not recrawl sources, relax source identity rules, clean PPI edges, or publish the final PP-20 master datasets.

## 2. Dependencies and current readiness

### Upstream contracts

- PP-10: shared architecture, canonical data ownership, and data contracts.
- PP-12: canonical protein records and existing identifier mapping contracts.
- PP-13: AlphaFold structures and source associations.
- PP-14: STRING crosswalk and identity validation policy.
- PP-15: UniProt accessions, mappings, and GO annotations.
- PP-16: validated artifact manifests, immutable URIs, checksums, and provenance.
- PP-17: versioned typed staging datasets, quality summaries, and source lineage.

### Known readiness constraints at planning time

- STRING crosswalk is available in PP-17 staging: 10 rows, 3 mapped, 7 unresolved, 0 quarantined.
- STRING validated interaction records were not published. PP-18 must not infer or construct PPI edges from raw STRING links.
- AlphaFold artifact manifest is not available to PP-17; its source stage is blocked.
- UniProt published object is unavailable to PP-17; its source stage is blocked.
- GO artifact manifest is not available to PP-17; its source stage is blocked.

Re-run a read-only readiness inventory at implementation start. These states may change, but no source is considered ready without a PP-16-published validated artifact and a successful PP-17 staging output.

## 3. Scope

### In scope

1. Audit existing canonical protein schema, UUID ownership, identifier mapping tables, and PP-17 staging schemas before designing joins.
2. Define a versioned canonical protein integration contract with explicit primary key, source identifiers, mapping status, and lineage.
3. Integrate only source records with verified identity and compatible source contracts.
4. Preserve unresolved, ambiguous, conflicting, and unavailable source associations as explicit outcomes; never silently discard them.
5. Make joins deterministic, cardinality-aware, and repeatable.
6. Produce a bounded sample integration result and quality/reconciliation report for the current human cohort (taxon_id=9606, UP000005640, sample limit 10).

### Explicitly out of scope

- Re-crawling AlphaFold, UniProt, STRING, or GO.
- Changing PP-14 alias allowlists, Ensembl/UniProt identity rules, confidence thresholds, or mapping policy.
- Gene-symbol inference, fuzzy matching, sequence-similarity fallback, or any unverified identifier coercion.
- Creating new canonical UUIDs when an existing canonical protein record should be reused.
- PPI endpoint resolution, edge filtering, deduplication, confidence aggregation, or graph-ready edge creation (PP-19).
- Final protein master/PPI Parquet publication and downstream dataset release (PP-20).
- JanusGraph loading, embeddings, and model training.

## 4. Implementation strategy

### Step 0 — Readiness and schema audit (read-only)

Inspect repository migrations, ORM/domain models, existing identifier mapping logic, PP-17 staging schemas, and actual staging outputs. Do not assume table or column names from documentation alone.

**To-do**
- [ ] Record current base branch commit and verify the PP-17 merge is present.
- [ ] Inspect canonical protein UUID creation/ownership and all existing uniqueness constraints.
- [ ] Inspect identifier mapping tables/models and their actual key, status, and provenance fields.
- [ ] Inspect PP-17 staging schemas and sample rows for every available source.
- [ ] Re-check PP-16 manifests, checksums, and PP-17 source readiness for AlphaFold, UniProt, GO, and STRING crosswalk.
- [ ] Produce a source readiness and schema compatibility matrix.
- [ ] Identify existing canonical IDs that must be reused; do not create a parallel identity registry.

**Gate:** implementation may integrate only sources with validated PP-16 artifacts, successful PP-17 staging outputs, and known schema contracts. Missing or unpublished artifacts remain blocked, not empty.

### Step 1 — Define canonical identity and join contracts

Specify the canonical protein key and permitted join paths based on the existing repository model and verified upstream mapping contracts.

**To-do**
- [ ] Document the canonical protein UUID owner and its lifecycle.
- [ ] Define permitted exact-key joins for UniProt accession, existing canonical protein UUID, AlphaFold association, and other source IDs where verified.
- [ ] Define accepted mapping statuses and explicit handling for unresolved, ambiguous, conflicting, and missing identifiers.
- [ ] Define join cardinality expectations and uniqueness constraints for every relationship.
- [ ] Define nullability, taxon constraints, source release/version, and lineage requirements.
- [ ] Version the integration schema and document compatibility rules.

**Rules**
- Reuse an existing canonical UUID only when the source-to-canonical relationship is explicitly verified by repository contracts.
- Never manufacture a UUID from a source identifier or use a source identifier as a UUID.
- Never use gene symbols, display names, approximate matches, or sequence similarity as identity evidence.
- Do not turn unresolved or ambiguous mappings into canonical associations.
- Preserve source identifiers and mapping evidence even when a source cannot be joined.

### Step 2 — Implement deterministic canonical joins

Build composable transformations over PP-17 staging outputs. Keep source-specific parsing and validation in PP-17; keep PPI edge processing in PP-19.

**To-do**
- [ ] Join verified identifier mappings to existing canonical protein UUIDs using exact approved keys.
- [ ] Integrate STRING crosswalk rows only where mapping status and canonical UUID evidence permit it.
- [ ] Integrate UniProt mappings and GO annotations only after their validated artifacts are available and staged.
- [ ] Integrate AlphaFold protein/chain associations only after its validated artifact is available and staged.
- [ ] Preserve one-to-many source relationships in explicit association records instead of duplicating canonical protein rows.
- [ ] Detect duplicate keys, conflicting UUID assignments, unexpected many-to-many joins, and taxon mismatches.
- [ ] Make output ordering and conflict selection deterministic; fail closed when a conflict cannot be resolved by an explicit contract.
- [ ] Retain rejected/unresolved associations with stable reason codes and lineage.

### Step 3 — Produce canonical integration outputs

Define outputs that PP-19 and PP-20 can consume without redefining identity semantics.

**To-do**
- [ ] Produce a canonical protein integration dataset keyed by the existing canonical UUID.
- [ ] Produce source-to-canonical association outputs with source ID, source/version, mapping status, evidence, and lineage.
- [ ] Produce unresolved/conflict outputs with deterministic reason codes.
- [ ] Attach source manifest URI/SHA, artifact URI/SHA, schema version, source release, and PP-17 run reference to integrated records.
- [ ] Produce a reconciliation report with input, joined, unresolved, ambiguous, conflicting, and quarantined counts per source.
- [ ] Record output schema version, run parameters, code version, output URI, and checksum.

Do not publish a final PP-20 master dataset from this task. Use the repository's existing staging/output conventions and agree on the handoff format before introducing new publication mechanisms.

### Step 4 — Test correctness and reproducibility

Use fixtures plus the existing bounded cohort. Do not expand to the full human proteome.

**To-do**
- [ ] Unit-test exact-key joins, UUID reuse, null handling, taxon checks, and source association cardinality.
- [ ] Test unresolved, ambiguous, duplicate, conflicting, and missing source identifiers.
- [ ] Test that gene-symbol-only and fuzzy/sequence-based matches are never accepted.
- [ ] Test that one-to-many source associations do not duplicate canonical protein entities.
- [ ] Test deterministic output under repeated runs and reordered input rows.
- [ ] Test missing/unpublished artifacts separately from valid published zero-row artifacts.
- [ ] Add integration tests against the actual PP-17 staging output contracts.
- [ ] Reconcile all input/output counts and verify lineage propagation.
- [ ] Run Ruff, formatting, Mypy, unit tests, relevant integration tests, and CI.

## 5. Deliverables

- Readiness and schema compatibility audit grounded in current migrations, models, and PP-17 outputs.
- Versioned canonical protein integration schema and documented exact-key join contracts.
- Deterministic canonical protein and source-association staging outputs for all ready sources.
- Explicit unresolved/conflict outputs with stable reason codes and complete lineage.
- Automated unit/integration/data-regression tests.
- Bounded sample report, per-source reconciliation metrics, and PP-19/PP-20 handoff notes.

## 6. Acceptance criteria

- [ ] Canonical UUID ownership and uniqueness rules are verified from actual repository schema/models.
- [ ] Existing canonical UUIDs are reused; no parallel or synthetic identity registry is introduced.
- [ ] Every accepted source association is supported by an explicit verified mapping contract.
- [ ] No gene-symbol inference, fuzzy matching, sequence-similarity fallback, or PP-14 policy relaxation is introduced.
- [ ] Unresolved, ambiguous, conflicting, and unavailable records remain observable with reason codes.
- [ ] Joins enforce documented cardinality, taxon, and uniqueness constraints.
- [ ] One-to-many source associations do not multiply canonical protein entities.
- [ ] Every output preserves source and PP-16/PP-17 lineage.
- [ ] Repeated runs over identical inputs/configuration produce logically identical outputs.
- [ ] Missing/unpublished sources are distinguishable from valid empty datasets.
- [ ] Bounded cohort reconciliation is complete and explainable.
- [ ] CI passes relevant lint, type-check, unit, integration, and CLI checks.
- [ ] PP-14 identity policy and PP-19/PP-20 ownership boundaries remain unchanged.

## 7. Testing strategy

- **Contract tests:** canonical UUID constraints, source identifier schemas, join keys, cardinality, and lineage.
- **Unit tests:** exact matching, unresolved/conflicting outcomes, nulls, taxon mismatch, deterministic ordering, and reason codes.
- **Integration tests:** PP-17 staging inputs joined against the existing canonical model and identifier mapping contracts.
- **Data regression:** per-source counts, unique canonical UUIDs, association counts, unresolved/conflict counts, and lineage completeness.
- **Reproducibility:** repeat-run logical equality and input-order invariance on the bounded cohort.

## 8. Cross-task handoff

- **PP-19:** canonical protein UUIDs plus verified source associations and lineage. PP-19 owns STRING/PPI endpoint resolution and edge cleaning.
- **PP-20:** canonical protein integration outputs, versioned schemas, reconciliation reports, and stable source lineage. PP-20 owns final protein master/PPI Parquet publication.
- **Handoff rule:** provide schema version, canonical key definition, source readiness, source manifest/run references, output URI/checksum, per-source counts, unresolved/conflict reason codes, and known limitations. Downstream tasks must consume this contract rather than inventing alternative identity rules.

## 9. Completion notes

Record the exact base/head commit, inspected migrations/models, source readiness matrix, join contracts, run parameters, input and output URIs/checksums, per-source reconciliation counts, quality metrics, test results, and any source blocked upstream.
