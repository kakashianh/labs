# PP-14C — Analyze Canonical Protein Cohort Resolution

## 1. Objective

Perform a strictly read-only, evidence-driven analysis of the existing 10-protein human cohort after the PP-14B.4 controlled STRING crawl completed successfully with three verified Ensembl aliases and seven unresolved/NO-GO Ensembl identities.

Determine what can and cannot be concluded about the seven NO-GO accessions in relation to their current UniProt canonical accessions and protein records. Distinguish exact accession identity, primary/secondary accession history, isoform relationships, obsolete/deleted accessions, and any representative/canonical protein relationship supported by authoritative evidence.

The goal is to recommend a safe future data-model and ingestion strategy without changing current identity ownership or biological meaning.

## 2. Accepted baseline evidence

- Cohort size: 10 human proteins, taxon 9606.
- All 10 original cohort records remain present with their existing protein UUIDs and original accessions.
- UniProt primary-accession resolution completed for all 10; source release 2026_04.
- Each protein has existing uniprot and uniprot_secondary mapping records.
- GO ingestion: 40 annotations seen, 0 inserted, 40 unchanged, 0 failed.
- AlphaFold sample: 10 structures and 10 verified protein associations; no ambiguous, mismatched, or failed associations.
- PP-14B.3 identity report: 10 records, 3 GO/verified, 7 NO-GO/not approved and not queried, 0 failed.
- Approved alias artifact SHA-256: b65f730b993ed0c1bd72edf4565d3d425db42861101b29699704810e8f125680.

Three approved Ensembl/STRING identity pairs:

| Original UniProt accession | Ensembl protein ID | STRING ID |
|---|---|---|
| A0A024R0Y4 | ENSP00000481091 | 9606.ENSP00000481091 |
| A0A024R161 | ENSP00000363412 | 9606.ENSP00000363412 |
| A0A024R1R8 | ENSP00000491117 | 9606.ENSP00000491117 |

Seven NO-GO accessions:

- A0A024QZ33
- A0A024QZ42
- A0A024QZP7
- A0A024QZW4
- A0A024QZX5
- A0A024R0K5
- A0A024R214

PP-14B.4 controlled retry:
- Dataset run: bf341273-ba02-49a4-bd0d-546b4e3ab3cb
- Job: 8a5f92a4-4acb-4b3f-94ce-41879be15df0
- Status: dataset run completed; job succeeded; retry_count 1.
- Release 12.5, taxon 9606, confidence threshold 700, cohort 10.
- mapped=3, unresolved=7, ambiguous=0.
- source_rows=10,826,054; unique_edges=0; accepted=0; below_threshold=0; out_of_cohort=1,766; self_loops=0; duplicates=0.
- Manifest and quality report were written to MinIO; validated_uri=None because no accepted interaction edges were published.
- Detailed-links source parsed successfully. Independent inspection found no pairwise edge among the three mapped STRING IDs at any score.
- Zero edges is therefore the observed induced-subgraph result for this cohort, not by itself evidence of a parser or ingestion failure.

## 3. Scope and non-goals

### In scope

1. Read-only inspection of the current schema, 10 protein records, associated mapping rows, GO annotations, structure associations, and ingestion provenance.
2. Reconstruct the exact relationship between each original cohort accession and its currently resolved primary accession.
3. Investigate each of the seven NO-GO accessions using authoritative UniProtKB evidence and existing repository resolution/cache evidence where available.
4. Classify each accession as one of:
   - exact same accession/current primary accession;
   - documented secondary accession of a primary entry;
   - isoform accession or isoform-specific relationship;
   - obsolete, deleted, merged, or replaced entry with authoritative evidence;
   - no authoritative relationship found;
   - inconclusive due to unavailable or conflicting evidence.
5. Determine whether any relationship is safe to represent as an alias, isoform, distinct protein, historical accession, or unresolved reference.
6. Trace implications for protein UUID ownership, UniProt mappings, GO annotations, AlphaFold structures, STRING aliases, and downstream PPI graph construction.
7. Produce a recommendation with explicit confidence, evidence source/version/date, and unresolved questions.

### Explicitly out of scope

- Any database write, SQL mutation, migration, schema change, or data cleanup.
- Any code, parser, cache, or configuration change.
- Any update to original/canonical accessions, protein UUIDs, mappings, GO annotations, or structure associations.
- Any promotion of the seven NO-GO accessions to GO for Ensembl/STRING alias use.
- Gene-symbol/name inference, sequence-similarity fallback, fuzzy matching, or best-match resolution.
- Automatic merging or deduplication of protein records.
- Any new STRING, AlphaFold, UniProt resolve, or GO ingestion run.
- Cohort expansion, confidence-threshold change, or PP-14B identity-policy change.

## 4. Investigation procedure

### Step 1 — Freeze and fingerprint baseline

Capture current branch/commit and working-tree state, the PP-14B.3 report checksum, and approved alias artifact checksum.

Capture read-only database evidence for all 10 proteins:
- protein UUID and organism/taxon;
- original and canonical accession;
- all mapping rows with namespace, source identifier, status, source/version, reason, and available provenance;
- GO annotation counts and representative annotation identifiers;
- AlphaFold structure associations and source/version;
- STRING mapping rows and relevant dataset-run/job identifiers.

Capture the successful PP-14B.4 run, job, provenance, manifest, raw artifact, and quality-report metadata. Preserve the historical failed attempt separately; do not conflate it with the successful retry.

Record query text, execution timestamp, database identity, and row counts. Never expose credentials.

### Step 2 — Reconstruct accession resolution

For each of the 10 original accessions, record:
- original accession;
- current primary/canonical accession;
- resolution status and reason;
- whether original and canonical values are identical;
- mapping namespace and source version;
- evidence timestamp and source;
- associated protein UUID.

Verify that the 10 original accessions remain uniquely and consistently associated with their existing UUIDs. Do not assume related accessions mean two existing UUIDs represent the same biological entity.

### Step 3 — Investigate the seven NO-GO accessions

For each NO-GO accession, inspect authoritative UniProtKB entry and accession-history evidence. Record only explicitly supported facts, including where available:
- whether the accession currently resolves as primary or secondary;
- current primary accession and entry identifier;
- accession status/history and documented replacement or merge;
- organism/taxon;
- whether evidence refers to a canonical protein entry or specific isoform;
- whether the relationship is exact, historical, secondary, isoform-specific, or absent;
- source endpoint/document, retrieval timestamp, and release/version.

Do not infer relationships from similar names, gene symbols, descriptions, or sequence similarity. A missing result is not proof that two accessions are unrelated. Distinguish 404/absence from API failure or incomplete evidence.

If live UniProtKB evidence differs from stored 2026_04 resolution evidence, preserve both snapshots and explain the difference. Do not overwrite cached or database evidence.

### Step 4 — Cross-check downstream lineage

For each cohort record and any discovered authoritative relationship:
- trace GO annotations to owning protein UUID and source accession/version;
- trace AlphaFold structure associations to the exact UniProt accession/isoform in structure metadata;
- trace STRING aliases to exact source accession and identity-verification evidence;
- identify whether artifacts are accession-, protein-UUID-, isoform-, or entry-scoped;
- identify risks of attaching one accession's annotations or structure to another record.

Do not claim records are interchangeable merely because primary accessions, annotations, or structure references appear related. Explain what the current schema can and cannot express.

### Step 5 — Evaluate representation options

Evaluate without implementing:
1. Preserve all 10 protein UUIDs and represent only authoritative secondary-accession relationships as mapping aliases.
2. Represent isoforms as explicit isoform-level entities or relationships, if supported by source evidence and the current model.
3. Preserve historical/obsolete accessions as provenance-only identifiers, not current aliases.
4. Keep unresolved or inconclusive accessions separate until stronger evidence exists.

For each option discuss biological correctness, schema compatibility, GO/AlphaFold lineage, STRING identity verification, reversibility/auditability, migration/backfill risks, and whether a separate task is required.

Do not merge records or reassign UUIDs merely to reduce unresolved counts.

### Step 6 — Produce an auditable report

Create a per-accession matrix for all 10 cohort records, distinguishing the seven NO-GO records from the three verified Ensembl identities.

For each conclusion include:
- observed fact;
- evidence source and release/version;
- retrieval timestamp;
- confidence: confirmed, supported, or inconclusive;
- impact on current records;
- recommended handling;
- prohibited inference or unresolved gap.

Conclude with one recommendation:
- no model change justified;
- alias-only model change may be justified, pending a separate plan;
- isoform-aware model change may be justified, pending a separate plan;
- evidence insufficient; preserve current records and policy.

Explicitly state that this task changed neither the database, repository implementation, nor ingestion artifacts.

## 5. Required deliverables

- Durable report under data/reports/, e.g. pp14c-canonical-cohort-analysis.md.
- Machine-readable per-accession evidence matrix under data/reports/, e.g. pp14c-accession-evidence.jsonl.
- Read-only database snapshot/query log under data/reports/.
- Source evidence references, release/version, and retrieval timestamps.
- GO, AlphaFold, and STRING lineage summary.
- Representation-options assessment and recommendation for the next separately reviewed task.
- Explicit PASS/FAIL/INCONCLUSIVE status for each acceptance criterion.

Do not commit credentials, access tokens, connection strings, or unredacted environment variables. Redact secrets from logs.

## 6. Acceptance criteria

- [ ] Baseline fingerprint includes exact PP-14B.3 report checksum and approved alias artifact checksum.
- [ ] All 10 cohort records appear exactly once in the evidence matrix.
- [ ] All seven NO-GO accessions are investigated individually.
- [ ] Every relationship is classified only from authoritative evidence; unavailable/conflicting evidence is inconclusive.
- [ ] Primary, secondary, historical/obsolete, and isoform relationships are not conflated.
- [ ] Original accessions, canonical accessions, and protein UUID ownership are documented and unchanged.
- [ ] GO, AlphaFold, and STRING lineage is traced to exact identifiers and owners where evidence permits.
- [ ] No gene-symbol, sequence-similarity, fuzzy, or best-match inference is used.
- [ ] No NO-GO accession is promoted to Ensembl/STRING alias eligibility.
- [ ] No database, repository, cache, or object-storage mutation is performed.
- [ ] No new crawl, resolution, or annotation-ingestion command is executed.
- [ ] Report recommends no change, alias-only, isoform-aware, or continued preservation.
- [ ] Conclusions are reproducible from recorded source/version/timestamp and query evidence.

## 7. Stop conditions and failure handling

Stop and report INCONCLUSIVE if:
- read-only database access cannot be confirmed;
- cohort differs from the accepted 10-record baseline;
- any protein UUID or original accession differs from the recorded baseline;
- source evidence is unavailable, rate-limited, malformed, or contradictory;
- a relationship would require an unapproved fallback;
- a command would write to the database, update a cache, create an ingestion run, or write to MinIO.

Do not attempt corrective writes. Preserve gathered evidence and state exactly what remains unverified.

## 8. Approval boundary

This is an evidence-only analysis plan. Approval authorizes read-only inspection and report generation only. It does not authorize code changes, database writes, migrations, accession remapping, UUID reassignment, cache refreshes, GO ingestion, AlphaFold/STRING crawls, or changes to the PP-14B identity gate.

Any implementation or data-model change must be proposed as a separate plan and receive separate explicit approval.
