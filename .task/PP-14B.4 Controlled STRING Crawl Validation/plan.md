# PP-14B.4 — Controlled STRING Crawl Validation

## Objective

Run one bounded STRING 12.5 human interaction crawl for the existing PP-12A/PP-15 cohort of 10 proteins after PP-14B.3 identity validation passed. The run must exercise the approved live UniProtKB → Ensembl → STRING alias path for exactly the three approved accessions while preserving the existing UniProt_AC / UniProt_ID behavior for all cohort members.

This is a controlled ingestion run, not a cohort expansion or mapping-policy change. Its purpose is to determine whether verified Ensembl aliases add valid interaction edges and to produce auditable evidence for the resulting dataset run, job, manifest, and MinIO artifacts.

## Evidence prerequisites

Accepted pre-run evidence:

- PP-14B.3 report: data/reports/string-identity-validation.jsonl.
- Exactly 10 records: 3 GO/verified, 7 NO-GO/not_approved_not_queried, 0 failed.
- All 10 cohort accessions appear exactly once, including A0A024QZ33.
- Alias artifact SHA-256: b65f730b993ed0c1bd72edf4565d3d425db42861101b29699704810e8f125680.
- STRING release 12.5; taxonomy 9606.

Approved identity pairs:

| UniProt accession | Expected Ensembl protein ID | STRING protein ID |
|---|---|---|
| A0A024R0Y4 | ENSP00000481091 | 9606.ENSP00000481091 |
| A0A024R161 | ENSP00000363412 | 9606.ENSP00000363412 |
| A0A024R1R8 | ENSP00000491117 | 9606.ENSP00000491117 |

Seven NO-GO accessions remain: A0A024QZ33, A0A024QZ42, A0A024QZP7, A0A024QZW4, A0A024QZX5, A0A024R0K5, A0A024R214.

The PP-14B.3 report authorizes Ensembl alias use only. It does not authorize changing canonical UniProt accessions, protein UUIDs, or the seven NO-GO decisions.

## Scope

### In scope

1. Read-only preflight of the current 10-protein cohort and relevant database state.
2. Verify the local STRING 12.5 taxon 9606 alias artifact against the pinned SHA-256 before ingestion.
3. Execute exactly one bounded crawl with the existing CLI contract:
   - release 12.5
   - taxon ID 9606
   - confidence threshold 700
   - sample limit 10
4. Permit Ensembl alias evidence only for the three PP-14B.3 GO/verified accessions, using the PP-14B.1 exact verifier and PP-14B.2 live revalidation.
5. Preserve existing UniProt_AC and UniProt_ID alias behavior for all cohort proteins. A NO-GO Ensembl decision is not a ban on otherwise valid UniProt namespace aliases.
6. Capture dataset run ID, job ID, crawl counters, manifest URI, artifact checksums, and database evidence.
7. Compare results with the PP-14 baseline and explain every changed counter.

### Explicitly out of scope

- Full-human STRING ingestion or cohort expansion.
- Changing STRING release, taxon, confidence threshold, or cohort selection.
- Relaxing exact accession, namespace, or taxonomy matching.
- Gene-symbol matching, sequence-similarity fallback, Ensembl REST fallback, or STRING best-match resolution.
- Promoting any NO-GO accession to GO.
- Updating canonical accessions, protein UUIDs, UniProt resolution rows, or GO annotations.
- Schema migrations, new tables, or persistent identity crosswalks.
- Changing PP-14B identity verification logic unless a separate defect is demonstrated and approved.
- Repeated retries that create additional dataset runs before investigating the previous run.

## Preflight and safety checks

Before invoking the crawl:

1. Confirm branch project/Protein3D-PPI and record working-tree state.
2. Confirm the PP-14B.3 report has exactly 10 valid JSONL records: 3 GO/verified, 7 NO-GO/not_approved_not_queried, 0 failed.
3. Confirm all expected accessions appear exactly once. The three GO records must contain the exact Ensembl and STRING IDs listed above.
4. Confirm all seven NO-GO records have outcome not_approved_not_queried, no expected Ensembl ID, and no matching STRING IDs.
5. Verify the alias artifact SHA-256 equals b65f730b993ed0c1bd72edf4565d3d425db42861101b29699704810e8f125680.
6. Capture a read-only database snapshot for the 10 cohort proteins: UUID, original accession, canonical accession, mapping status, and relevant existing STRING mapping/edge counts.
7. Inspect the current CLI help and implementation to confirm the crawl invokes PP-14B.2 live revalidation and PP-14B.1 exact verification before dataset-run creation/reuse. Do not assume undocumented flags exist.

If any preflight check fails, stop without starting ingestion.

## Execution contract

After confirming the actual current CLI help, use this command shape:

```bash
uv run --locked protein3d string-crawl \
  --release 12.5 \
  --taxon-id 9606 \
  --confidence-threshold 700 \
  --sample-limit 10 \
  --expected-aliases-sha256 b65f730b993ed0c1bd72edf4565d3d425db42861101b29699704810e8f125680
```

Capture stdout and stderr to a durable report log under data/reports/ (not /tmp). Do not execute concurrently or launch a second crawl while the first run is active.

The crawl must:

- Keep cohort size at 10.
- Revalidate live identity evidence for the three GO accessions only.
- Never send the seven NO-GO accessions to the PP-14B.2 live Ensembl identity revalidation path.
- Use exact approved Ensembl aliases only for the three GO accessions.
- Preserve ordinary UniProt namespace aliases and existing semantics.
- Retain confidence threshold 700 and existing edge filters/deduplication rules.
- Require `--expected-aliases-sha256`; verify the downloaded/restored aliases bytes before MinIO upload and parsing, and bind the expected pin plus observed checksum to run provenance.
- Fail closed if live evidence changes, the pinned alias artifact is missing/changed, or exact identity verification fails.
- Preserve existing idempotency and dataset-run semantics.

If implementation inspection shows the crawler cannot enforce these conditions, do not run it; create a separate implementation task for review.

## Post-run verification

### Crawl summary

Capture and verify:

- Cohort count.
- Mapped, unresolved, ambiguous, source row, unique edge, accepted edge, below-threshold, out-of-cohort, self-loop, and duplicate counters.
- Dataset run ID and job ID.
- Exit code and complete command log.

Do not interpret unique_edges=0 alone as a parser failure. Compare mapped cohort size with actual STRING source interactions among the mapped identifiers.

### Identity and database invariants

- The 10 cohort protein UUIDs and original/canonical accessions are unchanged.
- All seven NO-GO accessions remain NO-GO for Ensembl identity and were not queried by that identity-verification path.
- The three GO accessions still match their exact approved Ensembl stable IDs and STRING IDs.
- No unintended updates to UniProt resolution or GO annotation records occurred.
- No out-of-cohort protein is introduced.
- Database run/job records correspond to the reported run and have the expected terminal status.

### Artifact and provenance checks

- Record the manifest URI and verify the manifest exists.
- Verify the referenced raw STRING artifact exists in MinIO and its size/checksum matches the manifest.
- Verify release 12.5, taxon 9606, confidence threshold 700, cohort identity, and identity-evidence fingerprint in run parameters/manifest where supported.
- Record artifact and report checksums.

### Baseline comparison

Compare with the earlier PP-14 baseline:

| Metric | Baseline |
|---|---:|
| Cohort | 10 |
| Mapped | 2 |
| Unresolved | 8 |
| Ambiguous | 0 |
| Source rows | 10,826,054 |
| Unique edges | 0 |
| Accepted edges | 0 |
| Below threshold | 0 |
| Out of cohort | 888 |
| Self-loops | 0 |
| Duplicates | 0 |

Explain every changed counter. Distinguish newly mapped proteins due to approved exact Ensembl aliases, ordinary UniProt namespace mappings, interactions present among mapped cohort STRING IDs, and edges removed by confidence/cohort filters.

Do not assume the new crawl must produce edges. A successful run with zero accepted edges may still be valid if source data contains no qualifying interactions among the mapped cohort IDs.

## Deliverables

- Durable command log under data/reports/.
- Read-only preflight evidence.
- Post-run database verification output.
- Dataset run/job identifiers and status.
- Manifest and MinIO artifact verification, including checksums.
- Baseline comparison table with explanations.
- Concise audit summary with PASS/FAIL for every acceptance criterion.

Do not commit credentials, access tokens, or unredacted secrets.

## Acceptance criteria

- [ ] PP-14B.3 report contains exactly 10 unique cohort records: 3 GO/verified, 7 NO-GO/not_queried, 0 failed.
- [ ] Alias artifact SHA-256 matches the pinned value before crawl.
- [ ] Cohort remains exactly 10; original UUIDs and canonical accessions are unchanged.
- [ ] Only the three approved accessions can use Ensembl identity aliases, and each exact match is revalidated live.
- [ ] Seven NO-GO accessions generate no live Ensembl identity revalidation requests.
- [ ] Existing UniProt_AC / UniProt_ID behavior is unchanged for the cohort.
- [ ] Release 12.5, taxon 9606, and confidence threshold 700 are unchanged.
- [ ] Crawl exits successfully and dataset run/job reach the expected terminal state.
- [ ] Manifest and MinIO artifacts exist and pass integrity checks.
- [ ] All crawl counters are recorded and compared with baseline.
- [ ] No unintended changes to canonical identity, UniProt resolution, GO annotations, or out-of-cohort records occur.
- [ ] No schema changes, migrations, policy relaxation, or full-human ingestion occur.

## Rollback and failure handling

- Do not automatically delete or rewrite dataset runs, jobs, manifests, or MinIO artifacts after failed verification.
- Preserve failed runs and evidence for diagnosis.
- If incorrect mappings or edges are created, stop further ingestion and prepare a separately reviewed corrective plan.
- If live evidence differs from the pinned approval, fail closed and return to identity-policy review; do not auto-promote or fall back to another namespace.
- If artifact verification fails, stop and preserve evidence; do not silently substitute another artifact.

## Approval boundary

This plan authorizes preparation and review of one bounded crawl only. The actual crawl is a data-writing operation and must be run only after this plan is reviewed and explicitly approved. It does not authorize full-human ingestion or identity-policy changes.
