# PP-18 — Canonical association staging runbook

## Purpose

Reconcile the PP-17 validated STRING crosswalk with the checksum-verified primary UniProt mapping snapshot and reuse existing canonical protein UUIDs.

This command is local Spark staging only. It does not connect to PostgreSQL, write metadata tables, create UUIDs, publish PPI edges, or change PP-14 identity policy.

## Inputs

- PP-17 output directory containing `string-crosswalk/` Parquet.
- `data/cache/pp18/primary-uniprot-mappings.jsonl`.
- `data/cache/pp18/primary-uniprot-mappings.manifest.json`.

The mapping snapshot must satisfy the schema `pp18-primary-uniprot-mapping-snapshot-1.0`, query contract `primary_uniprot_mapping_to_canonical_protein_v1`, source `uniprot`, and source version `2026_04`. Its SHA-256, byte size, and row count are verified before Spark starts.

Only the primary `uniprot` namespace is accepted. The command never reads `uniprot_secondary`, PostgreSQL, STRING node aliases, gene symbols, or sequence similarity evidence.

## Run

From the repository root, adjust `CROSSWALK_DIR` only if the PP-17 output directory differs from the verified integration run:

```bash
set -o pipefail
LOG="data/reports/pp18-canonical-association-staging.log"
mkdir -p data/reports

uv run --locked --extra spark protein3d canonical-association-stage \
  --crosswalk-dir "data/processed/pp17-pr66-spark-integration-v2/string-crosswalk" \
  --mapping-snapshot "data/cache/pp18/primary-uniprot-mappings.jsonl" \
  --mapping-manifest "data/cache/pp18/primary-uniprot-mappings.manifest.json" \
  --sample-limit 10 \
  --output-dir "data/processed/pp18-canonical-associations" \
  2>&1 | tee "$LOG"

STATUS=${PIPESTATUS[0]}
printf 'COMMAND_EXIT_STATUS=%s\n' "$STATUS" | tee -a "$LOG"
```

The command intentionally does not call `exit`; inspect `COMMAND_EXIT_STATUS` in the log. It also requires the PP-17 quarantine Parquet directory to exist and contain zero rows. A missing quarantine dataset or any quarantined row stops PP-18 rather than silently dropping source observations.

## Outputs

- `canonical-source-associations/`: accepted source-to-canonical UUID associations.
- `canonical-association-decisions/`: one decision per selected PP-17 crosswalk row.
- `pp18-quality-summary.json`: counts, reason-code distribution, source versions, and snapshot lineage.

Every accepted association carries the PP-16 manifest/artifact lineage from PP-17 staging and the primary UniProt snapshot checksum/version.

## Expected bounded result

For the currently pinned PP-17 crosswalk and primary UniProt snapshot:

- 10 decision rows.
- 3 accepted association rows.
- 7 unresolved decisions retained.
- 0 duplicate association keys.
- No PostgreSQL writes or identity-policy changes.

These are regression expectations for the pinned inputs, not hardcoded production output counts. If the output differs, inspect the reason-code distribution and input lineage; do not repair or override mappings automatically.

## Review checks

After the command completes, verify:

1. `COMMAND_EXIT_STATUS=0`.
2. The quality summary reports 10 input decisions, 3 accepted associations, and 7 unresolved decisions.
3. The accepted output contains only the three crosswalk rows whose exact primary UniProt bridge and embedded UUID agree.
4. The unresolved output preserves all seven PP-14 unresolved accessions and their reason codes.
5. Both Parquet outputs include source manifest, source artifact, source schema, and mapping snapshot lineage.
6. A repeat run produces logically identical rows and schemas; do not compare Parquet part-file names or physical file hashes.

The current output is a PP-18 staging artifact only. PP-19 owns PPI endpoint resolution and edge construction; PP-20 owns final master/PPI datasets.
