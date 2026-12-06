# PP-18 — Canonical association staging design

## 1. Purpose

Define a bounded, deterministic staging contract that reconciles the PP-17 validated STRING crosswalk with existing canonical protein UUIDs through the live-verified primary UniProt mapping table.

This is design-only. It does not implement Spark transformations, alter metadata schema, insert protein_id_mappings, create UUIDs, publish PPI edges, or modify PP-14 identity policy.

## 2. Verified evidence

### 2.1 Canonical UUID bridge

The read-only Codespaces verification recorded:

- 10 primary UniProt mapping rows, all resolved.
- 10 distinct source accessions and 10 distinct target UUIDs.
- No null targets, missing target proteins, duplicate primary source identities, or duplicate canonical accessions.
- All target proteins exist and have organism_id=9606.
- Every primary protein_id_mappings.source_id exactly equals its target proteins.canonical_accession.
- Each of the 10 canonical proteins has exactly one primary UniProt mapping.
- uniprot_secondary is a separate namespace and is excluded from this join.

The mapping-level protein_id_mappings.canonical_accession was NULL for these rows. This is allowed: the verified identity predicate is mapping.source_id = proteins.canonical_accession, with UUID equality through mapping.protein_id = proteins.protein_id. A NULL optional mapping-level convenience field is not a mismatch.

### 2.2 PP-17 STRING crosswalk

The current PP-17 staging output has 10 rows: 3 mapped, 7 unresolved, 0 quarantined. STRING validated interaction records remain NOT_PUBLISHED.

The three reconciled mapped rows are:

| UniProt accession | STRING ID | Existing canonical protein UUID |
|---|---|---|
| A0A024R0Y4 | 9606.ENSP00000481091 | b4232454-7635-4c57-9701-1f5c9e999f9e |
| A0A024R161 | 9606.ENSP00000363412 | f5dacd59-a19d-4758-9a64-64334deb5ecd |
| A0A024R1R8 | 9606.ENSP00000491117 | b4ade9fa-91da-4c4e-b3c5-4d11bc314895 |

The seven unresolved accessions must remain unresolved. Their STRING node IDs are not canonical identity evidence:

| UniProt accession | STRING node ID | Current decision |
|---|---|---|
| A0A024R0K5 | 9606.ENSP00000221992 | unresolved |
| A0A024QZ33 | 9606.ENSP00000247026 | unresolved |
| A0A024QZ42 | 9606.ENSP00000264933 | unresolved |
| A0A024QZW4 | 9606.ENSP00000368981 | unresolved |
| A0A024QZP7 | 9606.ENSP00000378699 | unresolved |
| A0A024R214 | 9606.ENSP00000477715 | unresolved |
| A0A024QZX5 | 9606.ENSP00000484343 | unresolved |

These values are a verification snapshot, not constants to hardcode. The transformation must read current manifest-backed PP-17 outputs and a versioned primary UniProt mapping snapshot.

## 3. Exact join contract

1. Read the manifest-selected, checksum-verified PP-17 STRING crosswalk staging dataset.
2. Retain each row's original uniprot_accession, string_ids, mapping_status, reason_code, and taxon_id.
3. For a candidate mapped row, join crosswalk.uniprot_accession exactly to protein_id_mappings.source_id, with lower(source) = 'uniprot' and the explicitly selected primary source version.
4. Require mapping_status = 'resolved' and non-null protein_id.
5. Resolve that FK to the existing proteins.protein_id; require the protein row to exist and organism_id = '9606'.
6. Require the crosswalk's mapped protein_id to equal the UUID reached through the primary UniProt mapping. This is a consistency check, not an independent identity source.
7. Emit an accepted canonical association only if every predicate passes.

Do not join through uniprot_secondary, STRING IDs, gene symbols, display names, or approximate matching. Do not create an association for unresolved or ambiguous crosswalk rows.

### 3.1 Cardinality

For the current bounded cohort:

- Each primary UniProt accession must resolve to exactly one primary mapping row.
- Each primary mapping row must reference exactly one existing canonical protein.
- Each accepted mapped crosswalk row must resolve to exactly one canonical UUID.
- A crosswalk accession matching zero or multiple primary mappings is not accepted.
- A crosswalk row whose embedded mapped UUID differs from the UUID reached through UniProt is a conflict and must fail closed.
- Multiple source observations may refer to one canonical protein in future inputs; retain them as separate association records rather than duplicating canonical protein entities.

Do not assume current 1:1 cohort cardinality is a global invariant. Enforce it as an explicit run-time assertion for this source/version/cohort and report violations.

## 4. Output datasets

Use existing PP-17 Spark staging conventions and object-storage publication approach. Do not introduce a database table or write to PostgreSQL.

### 4.1 Accepted canonical associations

Suggested logical dataset: canonical-source-associations.

One row per accepted source association, with at least:

| Field | Type | Meaning |
|---|---|---|
| protein_id | string (UUID representation) | Existing canonical UUID; never generated here |
| source | string | string |
| source_id | string | Exact STRING node identifier |
| source_version | string | STRING release, currently 12.5 |
| uniprot_accession | string | Exact bridge accession from crosswalk |
| mapping_status | string | Accepted status, currently mapped |
| taxon_id | integer | Source taxon, expected 9606 |
| identity_method | string | Versioned contract label: string_crosswalk_to_primary_uniprot_uuid_v1 |
| mapping_evidence | string | Deterministic explanation of the verified two-hop path |
| source_manifest_uri | string | PP-16 manifest URI |
| source_manifest_sha256 | string | PP-16 manifest checksum |
| source_artifact_uri | string | Validated crosswalk artifact URI |
| source_artifact_sha256 | string | Validated crosswalk checksum |
| source_schema_version | string | PP-16 artifact schema version |
| staging_run_id | string | PP-17 staging run reference |
| mapping_snapshot_version | string | Explicit version/snapshot identifier for primary UniProt mapping input |

Finalize exact schema and nullable rules against existing project conventions before coding. Avoid opaque JSON serialization when typed lineage columns are available.

### 4.2 Reconciliation decisions

Suggested logical dataset: canonical-association-decisions.

Retain one decision row for every input crosswalk row, including accepted rows, so the run accounts for the complete input. Include original crosswalk identifiers and status, optional resolved UUID, decision status, stable reason code, and complete source lineage.

Initial reason-code contract:

| Decision | Reason code |
|---|---|
| Accepted exact two-hop bridge | ACCEPTED_EXACT_UNIPROT_UUID_BRIDGE |
| Crosswalk already unresolved | Preserve PP-17 reason code when present; otherwise SOURCE_MAPPING_UNRESOLVED |
| Crosswalk ambiguous | SOURCE_MAPPING_AMBIGUOUS |
| No primary UniProt mapping | PRIMARY_UNIPROT_MAPPING_NOT_FOUND |
| Multiple primary UniProt mappings | PRIMARY_UNIPROT_MAPPING_NOT_UNIQUE |
| Mapping not resolved or target null | PRIMARY_UNIPROT_MAPPING_NOT_RESOLVED |
| UUID FK target absent | CANONICAL_PROTEIN_NOT_FOUND |
| Non-human target or taxon mismatch | TAXON_MISMATCH |
| Crosswalk UUID differs from verified bridge UUID | CANONICAL_UUID_CONFLICT |
| Missing/invalid required field | Preserve existing PP-17 quarantine reason |

Reason codes must be deterministic and mutually interpretable. Define and test stable precedence when multiple failures occur; retain diagnostic detail so no failure is hidden.

### 4.3 Run-level quality report

Report at least:

- Input crosswalk rows and accepted association rows.
- Unresolved and ambiguous source rows retained.
- Missing, non-unique, or non-resolved primary mapping counts.
- Missing canonical UUID target, taxon mismatch, and UUID conflict counts.
- Duplicate association key and quarantined input counts.
- Distinct canonical UUID count.
- Input/output schema versions, run parameters, source release, and lineage references.

For the currently verified snapshot, expected reconciliation is 10 input decisions = 3 accepted + 7 unresolved, with zero quarantine/conflict/missing-target outcomes. These are regression expectations for the same immutable inputs, not hardcoded production logic.

## 5. Determinism and idempotency

- Discover source artifacts only through PP-16 manifests and PP-17 staging metadata; never scan arbitrary MinIO prefixes or infer object keys.
- Validate manifest and artifact checksum/size before reading.
- Bind the primary UniProt mapping input to an explicit, reproducible snapshot/version. A live mutable database query without a captured snapshot is insufficient provenance for reproducible staging.
- Define stable association identity from the namespaced source key, e.g. (source, source_id, source_version, protein_id); reject duplicate keys or report them deterministically.
- Sort by stable business keys before any sample limiting or output ordering.
- Do not use generated UUIDs, timestamps, Spark partition IDs, or random values as record identity.
- Repeat-run verification compares logical records and schemas, not physical Parquet filenames or byte-for-byte hashes where writer metadata can vary.
- Record code revision, run parameters, mapping snapshot identifier, and all input lineage in the run report.

## 6. Readiness and implementation gates

Before implementation, re-check:

1. PR #70's UniProt verification runbook is merged and present in the base branch.
2. Current Alembic revision and live schema still match the audited model.
3. Primary UniProt mappings remain resolved, one-to-one for this 10-protein cohort, and all targets remain human canonical proteins.
4. Current PP-17 STRING crosswalk manifest and artifact still pass integrity validation.
5. The three mapped crosswalk UUIDs still equal the UUIDs reached through primary UniProt.
6. Seven unresolved rows remain unresolved unless new PP-14-approved evidence changes their status.
7. No newer primary UniProt mapping snapshot has appeared without being recorded in lineage.

If any predicate fails, stop and update the reconciliation report/design; do not auto-repair mappings or weaken identity rules.

## 7. Explicit non-goals and safety boundaries

- No INSERT/UPDATE/DELETE/DDL or migration.
- No writes to protein_id_mappings or any other metadata table.
- No canonical UUID generation or mutation.
- No new identity registry.
- No modification to PP-14 alias policy, identity validation, or confidence threshold.
- No gene-symbol inference, fuzzy matching, sequence-similarity fallback, or STRING-node-to-UUID inference.
- No raw STRING links as a substitute for a validated crosswalk.
- No PPI endpoint resolution, edge construction, deduplication, or graph output (PP-19).
- No final protein master/PPI Parquet publication (PP-20).

## 8. Implementation plan after design approval

1. Re-audit current source readiness and inspect existing Spark staging and metadata repository APIs.
2. Define how to materialize a consistent, versioned primary UniProt mapping snapshot without database writes. If no supported snapshot mechanism exists, stop and propose a separate auditable read-only export contract.
3. Implement schema-first exact reconciliation and decision outputs in the PP-18 Spark module.
4. Add unit tests for accepted/rejected paths, cardinality violations, nulls, taxon mismatch, UUID conflict, duplicate keys, and input-order invariance.
5. Add integration tests using the real PP-17 crosswalk output and a fixed, versioned mapping snapshot fixture.
6. Run the bounded cohort, verify 3 accepted + 7 unresolved, compare repeat-run logical equality, and audit full lineage.
7. Run Ruff lint/format, Mypy, unit tests, Spark tests, relevant integration tests, CLI smoke tests, and CI.

## 9. Acceptance criteria

- [ ] Exact two-hop bridge is implemented; no alternate identity path is used.
- [ ] Existing canonical UUIDs are reused without creation or mutation.
- [ ] Every accepted association passes source status, cardinality, target-existence, taxon, and UUID-consistency checks.
- [ ] All 10 crosswalk input rows have exactly one reconciliation decision.
- [ ] Current snapshot yields 3 accepted associations and 7 unresolved decisions, with zero conflicts/quarantine.
- [ ] Ambiguous, missing, duplicate, non-resolved, missing-target, taxon-mismatch, and UUID-conflict cases have automated tests and stable reason codes.
- [ ] Accepted and decision datasets preserve manifest, artifact, schema, source-version, staging-run, and mapping-snapshot lineage.
- [ ] Reordered input and repeat runs produce logically identical outputs.
- [ ] Missing/unpublished artifacts remain distinguishable from valid zero-row artifacts.
- [ ] No database writes, schema changes, UUID creation, PP-14 policy changes, or PP-19/PP-20 scope leakage.
- [ ] Quality gates and CI pass.

## 10. Handoff

PP-18 will provide PP-19/PP-20 with accepted source associations, full reconciliation decisions, versioned schemas, mapping snapshot provenance, per-source quality metrics, and known limitations. Downstream tasks must consume the existing canonical protein_id and this verified association contract; they must not reconstruct identity from STRING node identifiers.
