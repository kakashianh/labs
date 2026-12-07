# PP-19 Step 0 — Source readiness and contract audit

## Purpose

Run a bounded, read-only audit of the exact PP-14 STRING manifest, PP-17 staging outputs, and PP-18 canonical association outputs before PP-19 implementation.

The audit verifies object-store manifest/artifact integrity and local staging contracts. It does not crawl sources, rerun Spark ingestion, write PostgreSQL, write MinIO objects, modify Parquet outputs, or construct interaction edges.

## Known baseline to re-check

The last verified project state recorded:

- STRING release `12.5`, human taxon `9606`, cohort size `10`.
- PP-14 run `bf341273-ba02-49a4-bd0d-546b4e3ab3cb`.
- Manifest URI:
  `s3://protein3d-artifacts/artifacts/raw/string/version=12.5/runs/bf341273-ba02-49a4-bd0d-546b4e3ab3cb/manifest-4ca3015628f6230c1175680e696cd528cb967e5685e877f9eca9b7821adbc38e.jsonl`
- Expected manifest SHA-256:
  `4ca3015628f6230c1175680e696cd528cb967e5685e877f9eca9b7821adbc38e`.
- PP-17 integration output:
  `data/processed/pp17-pr66-spark-integration-v2`.
- PP-18 output:
  `data/processed/pp18-canonical-associations`.
- PP-18 primary mapping snapshot:
  `data/cache/pp18/primary-uniprot-mappings.jsonl` with companion manifest.
- Historical PP-17 status: 10 crosswalk rows, 10 rejected-interaction rows, zero quarantined rows; `validated_interactions=NOT_PUBLISHED`.
- Historical PP-18 status: 10 decisions, 3 accepted associations, 7 unresolved decisions, zero quarantined crosswalk rows.

These are pinned regression expectations, not permission to hardcode a successful production status. If the manifest or files have legitimately changed, stop and reconcile the new evidence before updating this audit contract.

## Read-only boundary

The command below:

- downloads the exact manifest and only the manifest-selected validated crosswalk, rejected-interaction, and quality-report objects into a temporary directory;
- verifies SHA-256 and byte size against the manifest;
- reads local JSON/JSONL metadata and existing Parquet datasets;
- uses Spark only for Parquet reads, schema inspection, and row counts;
- writes one log under `data/reports/`.

It does not call `spark-ingest` or `canonical-association-stage`. Do not run either command as part of Step 0 because they write staging outputs.

## One grouped Codespaces command

Run from the repository root. The command uses the existing Codespaces MinIO/PostgreSQL application settings but does not connect to PostgreSQL. It does not use `/tmp` and does not invoke a shell `exit`.

```bash
mkdir -p data/reports
set -o pipefail
LOG="data/reports/pp19-step0-source-readiness.log"

uv run --locked --extra spark python - <<'PY' 2>&1 | tee "$LOG"
from __future__ import annotations

import hashlib
import json
import tempfile
from pathlib import Path

from protein3d.config import get_settings
from protein3d.ingestion.manifest import parse_jsonl_manifest
from protein3d.ingestion.minio_storage import MinioObjectStore
from protein3d.ingestion.spark_staging import (
    _object_key_from_uri,
    _select_artifacts,
)

BUCKET = "protein3d-artifacts"
MANIFEST_URI = (
    "s3://protein3d-artifacts/artifacts/raw/string/version=12.5/runs/"
    "bf341273-ba02-49a4-bd0d-546b4e3ab3cb/"
    "manifest-4ca3015628f6230c1175680e696cd528cb967e5685e877f9eca9b7821adbc38e.jsonl"
)
MANIFEST_SHA256 = (
    "4ca3015628f6230c1175680e696cd528cb967e5685e877f9eca9b7821adbc38e"
)
PP17_DIR = Path("data/processed/pp17-pr66-spark-integration-v2")
PP18_DIR = Path("data/processed/pp18-canonical-associations")
SNAPSHOT = Path("data/cache/pp18/primary-uniprot-mappings.jsonl")
SNAPSHOT_MANIFEST = Path("data/cache/pp18/primary-uniprot-mappings.manifest.json")

def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)

def sha256(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()

print("===== PP-19 STEP 0 SOURCE READINESS AUDIT =====")
print("DATABASE_ACCESS=NONE")
print("POSTGRES_WRITES=NONE")
print("MINIO_WRITES=NONE")
print("STAGING_WRITES=NONE")
print(f"PP14_MANIFEST_URI={MANIFEST_URI}")
print(f"PP14_EXPECTED_MANIFEST_SHA256={MANIFEST_SHA256}")

settings = get_settings()
require(settings.object_storage_bucket == BUCKET, "Unexpected configured MinIO bucket")
store = MinioObjectStore(
    endpoint=settings.object_storage_endpoint,
    bucket=settings.object_storage_bucket,
    access_key=settings.object_storage_access_key,
    secret_key=settings.object_storage_secret_key.get_secret_value(),
    secure=settings.object_storage_secure,
    timeout_seconds=settings.external_request_timeout_seconds,
)

with tempfile.TemporaryDirectory(prefix="protein3d-pp19-audit-") as temp:
    root = Path(temp)
    manifest_path = root / "string-manifest.jsonl"
    manifest_size, manifest_checksum = store.get_file(
        _object_key_from_uri(MANIFEST_URI, BUCKET), manifest_path
    )
    require(manifest_checksum == MANIFEST_SHA256, "PP-14 manifest SHA-256 mismatch")
    records = parse_jsonl_manifest(manifest_path)
    artifacts = _select_artifacts(records, expected_bucket=BUCKET)

    print("\n===== PP-14 MANIFEST RECORDS =====")
    for record in records:
        metadata = record.get("metadata") or {}
        print(json.dumps({
            "artifact_name": metadata.get("artifact_name"),
            "status": record.get("status"),
            "source": record.get("source"),
            "source_version": record.get("source_version"),
            "schema_version": record.get("schema_version"),
            "object_uri": record.get("object_uri"),
            "checksum": record.get("checksum"),
            "size_bytes": record.get("size_bytes"),
        }, sort_keys=True))

    for name, artifact in sorted(artifacts.items()):
        local_path = root / f"{name}.payload"
        actual_size, actual_checksum = store.get_file(artifact.object_key, local_path)
        require(actual_size == artifact.size_bytes, f"{name} byte-size mismatch")
        require(actual_checksum == artifact.checksum, f"{name} SHA-256 mismatch")
        print(
            f"PP14_ARTIFACT_{name.upper().replace('-', '_')}=VERIFIED "
            f"status={artifact.status} bytes={actual_size} sha256={actual_checksum}"
        )
        if name == "quality-report":
            quality = json.loads(local_path.read_text(encoding="utf-8"))
            require(quality.get("source") == "string", "Unexpected quality-report source")
            require(str(quality.get("string_release")) == "12.5", "Unexpected STRING release")
            require(quality.get("taxon_id") == 9606, "Unexpected STRING taxon")
            print("PP14_QUALITY_REPORT_SCHEMA=" + str(quality.get("schema_version")))
            print("PP14_QUALITY_REPORT_MAPPING_COVERAGE=" + str(quality.get("mapping_coverage")))
            print("PP14_QUALITY_REPORT_MAPPED=" + str(quality.get("mapped_proteins")))
            print("PP14_QUALITY_REPORT_UNRESOLVED=" + str(quality.get("unresolved_proteins")))

    interaction_candidates = []
    for record in records:
        metadata = record.get("metadata") or {}
        name = str(metadata.get("artifact_name", "")).lower()
        if "interaction" in name and "rejected" not in name:
            if record.get("status") == "validated":
                interaction_candidates.append(record)
    print(f"PP14_VALIDATED_INTERACTION_CANDIDATES={len(interaction_candidates)}")
    for item in interaction_candidates:
        print("PP14_VALIDATED_INTERACTION_CANDIDATE_URI=" + str(item.get("object_uri")))

print("\n===== PP-17 LOCAL STAGING CONTRACT =====")
pp17_path = PP17_DIR / "pp17-quality-summary.json"
require(pp17_path.is_file(), f"Missing PP-17 quality summary: {pp17_path}")
pp17 = json.loads(pp17_path.read_text(encoding="utf-8"))
require(pp17.get("pipeline") == "PP-17", "Unexpected PP-17 summary pipeline")
require(pp17.get("manifest_uri") == MANIFEST_URI, "PP-17 manifest URI does not match pinned PP-14 run")
require(pp17.get("manifest_sha256") == MANIFEST_SHA256, "PP-17 manifest checksum mismatch")
require(pp17.get("validated_interactions") == "NOT_PUBLISHED", "PP-17 interaction readiness changed; review before proceeding")
print("PP17_MANIFEST_LINEAGE=VERIFIED")
print("PP17_VALIDATED_INTERACTIONS=" + str(pp17.get("validated_interactions")))
print("PP17_CROSSWALK_ROWS=" + str(pp17.get("crosswalk_rows")))
print("PP17_REJECTED_ROWS=" + str(pp17.get("rejected_rows")))
print("PP17_CROSSWALK_QUARANTINED=" + str(pp17.get("crosswalk_quarantined_rows")))
print("PP17_REJECTED_QUARANTINED=" + str(pp17.get("rejected_quarantined_rows")))
print("PP17_ARTIFACTS=" + json.dumps(pp17.get("artifacts", {}), sort_keys=True))

print("\n===== PP-18 PRIMARY UNIPROT SNAPSHOT =====")
require(SNAPSHOT.is_file(), f"Missing primary UniProt snapshot: {SNAPSHOT}")
require(SNAPSHOT_MANIFEST.is_file(), f"Missing primary UniProt snapshot manifest: {SNAPSHOT_MANIFEST}")
snapshot_payload = SNAPSHOT.read_bytes()
snapshot_manifest = json.loads(SNAPSHOT_MANIFEST.read_text(encoding="utf-8"))
snapshot_rows = [
    json.loads(line) for line in snapshot_payload.decode("utf-8").splitlines() if line.strip()
]
require(snapshot_manifest.get("schema_version") == "pp18-primary-uniprot-mapping-snapshot-1.0", "Unexpected snapshot schema")
require(snapshot_manifest.get("query_contract") == "primary_uniprot_mapping_to_canonical_protein_v1", "Unexpected snapshot query contract")
require(snapshot_manifest.get("source") == "uniprot", "Unexpected snapshot source")
require(str(snapshot_manifest.get("source_version")) == "2026_04", "Unexpected primary UniProt version")
require(snapshot_manifest.get("snapshot_sha256") == sha256(snapshot_payload), "Snapshot checksum mismatch")
require(snapshot_manifest.get("snapshot_size_bytes") == len(snapshot_payload), "Snapshot byte-size mismatch")
require(snapshot_manifest.get("row_count") == len(snapshot_rows), "Snapshot row-count mismatch")
print("PP18_SNAPSHOT_SCHEMA=" + str(snapshot_manifest.get("schema_version")))
print("PP18_SNAPSHOT_SOURCE_VERSION=" + str(snapshot_manifest.get("source_version")))
print("PP18_SNAPSHOT_ROWS=" + str(len(snapshot_rows)))
print("PP18_SNAPSHOT_SHA256=" + sha256(snapshot_payload))
print("PP18_SNAPSHOT_CHECKSUM=VERIFIED")

print("\n===== PP-18 ASSOCIATION STAGING CONTRACT =====")
pp18_path = PP18_DIR / "pp18-quality-summary.json"
require(pp18_path.is_file(), f"Missing PP-18 quality summary: {pp18_path}")
pp18 = json.loads(pp18_path.read_text(encoding="utf-8"))
require(pp18.get("pipeline") == "PP-18", "Unexpected PP-18 summary pipeline")
require(pp18.get("pp17_manifest_uri") == MANIFEST_URI, "PP-18 PP-17 manifest URI mismatch")
require(pp18.get("pp17_manifest_sha256") == MANIFEST_SHA256, "PP-18 PP-17 manifest checksum mismatch")
require(pp18.get("mapping_snapshot_sha256") == snapshot_manifest.get("snapshot_sha256"), "PP-18 snapshot lineage mismatch")
print("PP18_INPUT_ROWS=" + str(pp18.get("input_crosswalk_rows")))
print("PP18_ACCEPTED_ASSOCIATIONS=" + str(pp18.get("accepted_association_rows")))
print("PP18_UNRESOLVED_DECISIONS=" + str(pp18.get("unresolved_decision_rows")))
print("PP18_DUPLICATE_ASSOCIATION_KEYS=" + str(pp18.get("duplicate_association_keys")))
print("PP18_CROSSWALK_QUARANTINED=" + str(pp18.get("crosswalk_quarantined_rows")))
print("PP18_REASON_COUNTS=" + json.dumps(pp18.get("decision_reason_counts", {}), sort_keys=True))

from pyspark.sql import SparkSession
spark = (
    SparkSession.builder.master("local[*]")
    .appName("protein3d-pp19-step0-readiness-audit")
    .config("spark.ui.enabled", "false")
    .getOrCreate()
)
try:
    checks = [
        ("PP17_CROSSWALK", PP17_DIR / "string-crosswalk", {
            "source_manifest_uri", "source_manifest_sha256", "source_artifact_uri",
            "source_artifact_sha256", "source_schema_version", "source_version",
            "uniprot_accession", "mapping_status", "taxon_id", "string_ids",
        }),
        ("PP17_CROSSWALK_QUARANTINE", PP17_DIR / "string-crosswalk-quarantine", {
            "source_manifest_uri", "source_artifact_uri", "reason_code", "raw_json",
        }),
        ("PP18_ASSOCIATIONS", PP18_DIR / "canonical-source-associations", {
            "protein_id", "source", "source_id", "source_version", "uniprot_accession",
            "source_manifest_uri", "source_manifest_sha256", "source_artifact_uri",
            "source_artifact_sha256", "source_schema_version", "mapping_snapshot_sha256",
        }),
        ("PP18_DECISIONS", PP18_DIR / "canonical-association-decisions", {
            "uniprot_accession", "decision_status", "decision_reason_code",
            "source_manifest_uri", "source_manifest_sha256", "source_artifact_uri",
            "source_artifact_sha256", "mapping_snapshot_sha256",
        }),
    ]
    observed = {}
    for label, path, required_columns in checks:
        require(path.is_dir(), f"Missing Parquet staging directory: {path}")
        frame = spark.read.parquet(str(path))
        missing = sorted(required_columns.difference(frame.columns))
        require(not missing, f"{label} missing required columns: {missing}")
        count = frame.count()
        observed[label] = count
        print(f"{label}_ROWS={count}")
        print(f"{label}_SCHEMA={frame.schema.json()}")
    require(observed["PP17_CROSSWALK"] == int(pp17["crosswalk_rows"]), "PP-17 crosswalk row-count mismatch")
    require(observed["PP17_CROSSWALK_QUARANTINE"] == int(pp17["crosswalk_quarantined_rows"]), "PP-17 quarantine row-count mismatch")
    require(observed["PP18_ASSOCIATIONS"] == int(pp18["accepted_association_rows"]), "PP-18 association row-count mismatch")
    require(observed["PP18_DECISIONS"] == int(pp18["input_crosswalk_rows"]), "PP-18 decision row-count mismatch")
finally:
    spark.stop()

print("\n===== PP-19 READINESS DECISION =====")
if not interaction_candidates and pp17.get("validated_interactions") == "NOT_PUBLISHED":
    print("PP19_READINESS=BLOCKED_UPSTREAM")
    print("BLOCK_REASON=PP-14 has no validated interaction artifact published in the pinned manifest")
    print("PRODUCTION_EDGE_OUTPUTS=PROHIBITED")
else:
    print("PP19_READINESS=REQUIRES_MANUAL_REVIEW")
    print("REASON=Validated interaction candidate/status differs from the known baseline; do not infer READY automatically")
print("PP19_IDENTITY_INPUT=PP18 canonical-source-associations")
print("PP19_IDENTITY_ACCEPTED_ROWS=" + str(pp18.get("accepted_association_rows")))
print("PP19_IDENTITY_UNRESOLVED_ROWS=" + str(pp18.get("unresolved_decision_rows")))
print("AUDIT_RESULT=PASS")
PY

STATUS=${PIPESTATUS[0]}
printf 'COMMAND_EXIT_STATUS=%s\n' "$STATUS" | tee -a "$LOG"
printf 'LOG_FILE=%s\n' "$LOG" | tee -a "$LOG"
```

## Expected interpretation

If the pinned inputs remain unchanged, the expected conclusion is:

- PP-14 manifest and its published validated crosswalk/rejected-interaction/quality-report objects: checksums and sizes verified.
- PP-17 crosswalk staging and PP-18 association staging: schemas, row counts, and lineage verified.
- PP-18: 3 accepted canonical associations and 7 unresolved decisions.
- PP-14 validated interaction artifact: absent from the pinned manifest.
- Final state: `PP19_READINESS=BLOCKED_UPSTREAM`, not `READY` and not `VALID_EMPTY`.

The rejected-interactions artifact is a record of rejected source rows. It is not a validated interaction dataset and must not be used as PP-19 input.

## Stop conditions

Stop and return the complete log if any checksum, byte size, schema, lineage, required column, row count, or expected status check fails. Do not rerun ingestion or staging to make the audit pass. Do not query PostgreSQL as a substitute source for Spark. Do not read raw STRING detailed links as a fallback.

If the PP-14 manifest now contains a validated interaction artifact, classify it for manual review first. Verify its exact schema, score semantics, source filters, endpoint namespaces, taxon, release, and lineage against the PP-19 plan before changing the readiness decision.

## Deliverable

Attach `data/reports/pp19-step0-source-readiness.log` to the conversation. The log is local evidence and must not be committed. After reviewing it, record the observed manifest/artifact identifiers, schemas, row counts, and readiness state in the PP-19 completion notes before moving to Step 1.
