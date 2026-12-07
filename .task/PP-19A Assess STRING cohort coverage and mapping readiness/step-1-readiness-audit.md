# PP-19A Step 1 — Read-only source readiness and contract audit

## Purpose

Freeze and verify the already available inputs before designing larger cohort scenarios. This is a local, read-only audit. Run it from the repository root on branch `project/Protein3D-PPI` (or a clean worktree based on it).

## Safety boundary

This runbook must not:
- connect to PostgreSQL or MinIO;
- run any crawler, source download, network request, or refresh;
- write or modify source, cache, Parquet, manifest, or database artifacts;
- run PP-19 edge staging or publish PPI data;
- change identity matching, taxon, STRING release, or confidence threshold.

The only permitted write is the execution log under `data/reports/`. If any expected input is missing or has a different checksum, stop and report it; do not repair or replace it.

## Pinned assessment contract

| Item | Pinned value |
|---|---|
| Organism | Human |
| NCBI taxon | `9606` |
| UniProt reference proteome | `UP000005640` |
| STRING release | `12.5` |
| STRING score scale | `0..1000` |
| Confidence threshold | `700` |
| PP-14 run | `bf341273-ba02-49a4-bd0d-546b4e3ab3cb` |
| PP-14 manifest SHA-256 | `4ca3015628f6230c1175680e696cd528cb967e5685e877f9eca9b7821adbc38e` |
| PP-14 raw aliases SHA-256 | `b65f730b993ed0c1bd72edf4565d3d425db42861101b29699704810e8f125680` |
| PP-14 raw detailed-links SHA-256 | `2c447172e6440e77d019a19ebfc608b9fa9cac6501461b432868f0b0d359ba51` |
| PP-14 cohort snapshot SHA-256 (recorded in quality report) | `78cf27eeb79f358486a50ac2b6f13b3678e95271ef682fb1df786d274922f310` |
| PP-18 mapping snapshot | `data/cache/pp18/primary-uniprot-mappings.jsonl` |
| PP-18 mapping snapshot SHA-256 | `3d51e64c4b2a390ebf536e5eb79741a563af67d583b5abfe38593e30e92ce44a` |
| PP-18 mapping snapshot rows | `10` |
| PP-18 schema | `pp18-primary-uniprot-mapping-snapshot-1.0` |
| PP-18 query contract | `primary_uniprot_mapping_to_canonical_protein_v1` |
| PP-18 source version | `2026_04` |

The PP-14 manifest was previously verified at:
`s3://protein3d-artifacts/artifacts/raw/string/version=12.5/runs/bf341273-ba02-49a4-bd0d-546b4e3ab3cb/manifest-4ca3015628f6230c1175680e696cd528cb967e5685e877f9eca9b7821adbc38e.jsonl`

The PP-14 manifest SHA and artifact checksums above are recorded baseline evidence. This runbook deliberately does not access MinIO to re-fetch the manifest.

## Execution

Run the following as one grouped command from the repository root. It is strictly local and read-only except for the execution log. Every required check runs under fail-fast shell settings; a failed assertion stops the audit and produces a non-zero command status.

\`\`\`bash
set -o pipefail
mkdir -p data/reports
(
  set -Eeuo pipefail
  printf '%s\n' '===== PP-19A STEP 1 READ-ONLY READINESS AUDIT ====='
  date -u '+UTC=%Y-%m-%dT%H:%M:%SZ'
  printf '%s\n' 'DATABASE_ACCESS=NONE' 'MINIO_ACCESS=NONE' 'NETWORK_ACCESS=NONE'
  printf '%s\n' 'POSTGRES_WRITES=NONE' 'OBJECT_STORE_WRITES=NONE' 'STAGING_WRITES=NONE'

  printf '\n%s\n' '===== REPOSITORY STATE ====='
  git status --short --branch
  git rev-parse HEAD

  printf '\n%s\n' '===== AVAILABLE COHORT / SOURCE / REPORT FILES ====='
  for directory in data/cache data/processed data/reports .task; do
    if [ -d "$directory" ]; then
      find "$directory" -maxdepth 5 -type f \
        | grep -Ei '(cohort|9606|uniprot|pp14|pp17|pp18|string|manifest|quality)' \
        | sort || true
    else
      printf 'MISSING_DIRECTORY=%s\n' "$directory"
    fi
  done

  printf '\n%s\n' '===== PINNED RAW STRING ARTIFACTS ====='
  uv run --locked python - <<'PY'
import hashlib
from pathlib import Path

expected = {
    "data/cache/string/12.5/9606.protein.aliases.txt.gz": (
        "b65f730b993ed0c1bd72edf4565d3d425db42861101b29699704810e8f125680",
        19_777_800,
    ),
    "data/cache/string/12.5/9606.protein.links.detailed.txt.gz": (
        "2c447172e6440e77d019a19ebfc608b9fa9cac6501461b432868f0b0d359ba51",
        103_004_268,
    ),
}
for name, (expected_sha, expected_size) in expected.items():
    payload = Path(name).read_bytes()
    actual_sha = hashlib.sha256(payload).hexdigest()
    print(f"FILE={name}")
    print(f"BYTES={len(payload)}")
    print(f"SHA256={actual_sha}")
    assert len(payload) == expected_size, (name, len(payload), expected_size)
    assert actual_sha == expected_sha, (name, actual_sha, expected_sha)
print("RAW_STRING_ARTIFACTS_VALID=YES")
PY

  printf '\n%s\n' '===== PINNED PP-18 CANONICAL MAPPING SNAPSHOT ====='
  uv run --locked python - <<'PY'
import hashlib
import json
from collections import Counter
from pathlib import Path
from uuid import UUID

path = Path("data/cache/pp18/primary-uniprot-mappings.jsonl")
manifest_path = Path("data/cache/pp18/primary-uniprot-mappings.manifest.json")
expected_sha = "3d51e64c4b2a390ebf536e5eb79741a563af67d583b5abfe38593e30e92ce44a"
expected_size = 3400
expected_schema = "pp18-primary-uniprot-mapping-snapshot-1.0"
expected_contract = "primary_uniprot_mapping_to_canonical_protein_v1"

payload = path.read_bytes()
actual_sha = hashlib.sha256(payload).hexdigest()
manifest = json.loads(manifest_path.read_text())
rows = [json.loads(line) for line in payload.decode("utf-8").splitlines() if line.strip()]

print(f"SNAPSHOT_SHA256={actual_sha}")
print(f"SNAPSHOT_SIZE_BYTES={len(payload)}")
print(f"MANIFEST_SCHEMA_VERSION={manifest.get('schema_version')}")
print(f"QUERY_CONTRACT={manifest.get('query_contract')}")
print(f"SOURCE={manifest.get('source')}")
print(f"SOURCE_VERSION={manifest.get('source_version')}")
print(f"MANIFEST_ROWS={manifest.get('row_count')}")
print(f"TRANSACTION_READ_ONLY={manifest.get('transaction_read_only')}")
print(f"TRANSACTION_ISOLATION={manifest.get('transaction_isolation')}")
print(f"SNAPSHOT_ROWS={len(rows)}")
print(f"MAPPING_STATUS_COUNTS={dict(Counter(row.get('mapping_status') for row in rows))}")

assert actual_sha == expected_sha, (actual_sha, expected_sha)
assert len(payload) == expected_size, (len(payload), expected_size)
assert manifest.get("snapshot_sha256") == expected_sha
assert manifest.get("snapshot_size_bytes") == expected_size
assert manifest.get("snapshot_file") == str(path)
assert manifest.get("schema_version") == expected_schema
assert manifest.get("query_contract") == expected_contract
assert manifest.get("source") == "uniprot"
assert manifest.get("source_version") == "2026_04"
assert manifest.get("row_count") == 10
assert manifest.get("transaction_read_only") is True
assert len(rows) == 10

accessions = [row.get("source_id") for row in rows]
protein_ids = [row.get("protein_id") for row in rows]
assert all(accessions), "missing source_id"
assert len(set(accessions)) == 10, "source_id values are not unique"
assert len(set(protein_ids)) == 10, "canonical protein UUIDs are not unique"
for row in rows:
    assert row.get("mapping_status") == "resolved", row
    assert row.get("source") == "uniprot", row
    assert row.get("source_version") == "2026_04", row
    assert row.get("organism_id") == "9606", row
    UUID(str(row["protein_id"]))
print("UNIQUE_ACCESSIONS=10")
print("UNIQUE_CANONICAL_UUIDS=10")
print("SNAPSHOT_CONTRACT_VALID=YES")
PY

  printf '\n%s\n' '===== PP-17 CROSSWALK PARQUET PRESENCE / SCHEMA ====='
  test -d data/processed/pp17-pr66-spark-integration-v2/string-crosswalk
  uv run --locked python - <<'PY'
from pyspark.sql import SparkSession

spark = SparkSession.builder.master("local[1]").appName("pp19a-step1-readonly-audit").getOrCreate()
try:
    path = "data/processed/pp17-pr66-spark-integration-v2/string-crosswalk"
    frame = spark.read.parquet(path)
    row_count = frame.count()
    print(f"PP17_CROSSWALK_PATH={path}")
    print(f"PP17_CROSSWALK_ROWS={row_count}")
    print("PP17_CROSSWALK_SCHEMA_BEGIN")
    frame.printSchema()
    print("PP17_CROSSWALK_SCHEMA_END")
    counts = {row["mapping_status"]: row["count"] for row in frame.groupBy("mapping_status").count().collect()}
    print(f"PP17_MAPPING_STATUS_COUNTS={counts}")
    assert row_count == 10, row_count
    assert counts == {"mapped": 3, "unresolved": 7}, counts
finally:
    spark.stop()
PY

  printf '\n%s\n' '===== PRIOR PP-14 AUDIT EVIDENCE ====='
  for file in \
    data/reports/pp14-validated-interaction-investigation.log \
    data/reports/pp14-raw-interaction-crosswalk-analysis.log; do
    if [ -f "$file" ]; then
      printf 'FOUND=%s\n' "$file"
      grep -E 'AUDIT_RESULT=|COMMAND_EXIT_STATUS=|source_rows=|mapped=|unresolved=|exactly_one_endpoint_mapped=|both_endpoints_mapped=|cohort_snapshot_sha256|confidence_threshold|manifest' "$file" | tail -n 40 || true
    else
      printf 'NOT_FOUND=%s\n' "$file"
    fi
  done

  printf '\n%s\n' 'AUDIT_RESULT=PASS'
) 2>&1 | tee data/reports/pp19a-step1-readiness-audit.log
STATUS=\${PIPESTATUS[0]}
if [ "$STATUS" -eq 0 ]; then
  printf '%s\n' 'COMMAND_EXIT_STATUS=0' | tee -a data/reports/pp19a-step1-readiness-audit.log
else
  printf 'AUDIT_RESULT=BLOCKED\nCOMMAND_EXIT_STATUS=%s\n' "$STATUS" \
    | tee -a data/reports/pp19a-step1-readiness-audit.log
fi
\`\`\`


## Expected verification

- Raw aliases SHA-256 must equal `b65f730b993ed0c1bd72edf4565d3d425db42861101b29699704810e8f125680`.
- Raw detailed-links SHA-256 must equal `2c447172e6440e77d019a19ebfc608b9fa9cac6501461b432868f0b0d359ba51`.
- PP-18 mapping snapshot SHA-256 must equal `3d51e64c4b2a390ebf536e5eb79741a563af67d583b5abfe38593e30e92ce44a`.
- PP-18 manifest validation uses `schema_version` (not `schema`) and snapshot rows use `mapping_status` (not `status`). The manifest SHA-256, size, file path, row count, schema version, query contract, source, source version, and `transaction_read_only=true` must match the pinned values. The snapshot must contain 10 unique resolved accessions, 10 unique valid canonical UUIDs, and `organism_id=9606` on every row.
- Both raw STRING files must match their pinned SHA-256 values and byte sizes. The PP-17 crosswalk output must be present at the pinned path with 10 rows: 3 `mapped` and 7 `unresolved`. A missing path or any mismatch blocks the audit; do not guess another path or repair inputs.
- The baseline PP-14 cohort snapshot checksum is recorded in the pinned quality report as `78cf27eeb79f358486a50ac2b6f13b3678e95271ef682fb1df786d274922f310`. This Step 1 command does not claim to independently recompute it unless the original cohort snapshot file is found in the inventory.
- The execution runs in a fail-fast subshell (`set -Eeuo pipefail`), so a failed required command/assertion cannot be hidden by later successful commands. `AUDIT_RESULT=PASS` is emitted only after all required checks pass; otherwise the outer shell records `AUDIT_RESULT=BLOCKED` and a non-zero `COMMAND_EXIT_STATUS`. Do not download, refresh, regenerate, or overwrite inputs.

## Reporting

Return the complete contents of `data/reports/pp19a-step1-readiness-audit.log` for review. A successful read-only audit is not approval to expand the cohort, run crawlers, refresh sources, write to PostgreSQL/MinIO, stage edges, or publish PPI data. Those require separate decisions.
