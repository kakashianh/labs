"""Manifest-driven, bounded Spark staging for PP-17 validated STRING artifacts."""

from __future__ import annotations

import hashlib
import json
import shutil
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from urllib.parse import urlsplit

from protein3d.config import Settings
from protein3d.ingestion.manifest import parse_jsonl_manifest
from protein3d.ingestion.minio_storage import MinioObjectStore

SUPPORTED_STRING_RELEASE = "12.5"
SUPPORTED_MANIFEST_SCHEMA = "1.0"
SUPPORTED_ARTIFACTS = {
    "crosswalk": "validated",
    "rejected-interactions": "rejected",
    "quality-report": "validated",
}


@dataclass(frozen=True, slots=True)
class ManifestArtifact:
    """An immutable artifact selected from one verified source manifest."""

    name: str
    status: str
    uri: str
    object_key: str
    checksum: str
    size_bytes: int
    source_version: str
    schema_version: str


@dataclass(frozen=True, slots=True)
class SparkStagingSummary:
    """Deterministic PP-17 staging result and upstream readiness."""

    manifest_uri: str
    manifest_sha256: str
    crosswalk_rows: int
    rejected_rows: int
    output_dir: str
    validated_interactions: str
    alphafold: str
    uniprot: str
    go_annotations: str


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _object_key_from_uri(uri: str, expected_bucket: str) -> str:
    parsed = urlsplit(uri)
    key = parsed.path.lstrip("/")
    if parsed.scheme != "s3" or parsed.netloc != expected_bucket or not key:
        raise ValueError(f"Artifact URI must target s3://{expected_bucket}/: {uri}")
    if any(part in {"", ".", ".."} for part in key.split("/")):
        raise ValueError(f"Artifact URI contains an unsafe object key: {uri}")
    return key


def _select_artifacts(
    records: list[dict[str, Any]], *, expected_bucket: str
) -> dict[str, ManifestArtifact]:
    selected: dict[str, ManifestArtifact] = {}
    for index, record in enumerate(records, start=1):
        if record.get("source") != "string":
            continue
        if str(record.get("source_version")) != SUPPORTED_STRING_RELEASE:
            raise ValueError(f"Manifest line {index} has an unsupported STRING release")
        if str(record.get("schema_version")) != SUPPORTED_MANIFEST_SCHEMA:
            raise ValueError(f"Manifest line {index} has an unsupported manifest schema")
        metadata = record.get("metadata")
        if not isinstance(metadata, dict):
            raise ValueError(f"Manifest line {index} metadata must be an object")
        name = metadata.get("artifact_name")
        if name not in SUPPORTED_ARTIFACTS:
            continue
        expected_status = SUPPORTED_ARTIFACTS[str(name)]
        if record.get("status") != expected_status:
            raise ValueError(
                f"Artifact {name} must have manifest status {expected_status!r}"
            )
        checksum = record.get("checksum")
        size_bytes = record.get("size_bytes")
        uri = record.get("object_uri")
        if (
            record.get("checksum_algorithm") != "sha256"
            or not isinstance(checksum, str)
            or len(checksum) != 64
            or not isinstance(size_bytes, int)
            or size_bytes <= 0
            or not isinstance(uri, str)
        ):
            raise ValueError(f"Artifact {name} is missing valid SHA-256/size/URI metadata")
        artifact = ManifestArtifact(
            name=str(name),
            status=expected_status,
            uri=uri,
            object_key=_object_key_from_uri(uri, expected_bucket),
            checksum=checksum,
            size_bytes=size_bytes,
            source_version=SUPPORTED_STRING_RELEASE,
            schema_version=str(record["schema_version"]),
        )
        previous = selected.get(artifact.name)
        if previous is not None and previous != artifact:
            raise ValueError(f"Manifest contains conflicting {artifact.name} records")
        selected[artifact.name] = artifact

    for required in ("crosswalk", "quality-report"):
        if required not in selected:
            raise ValueError(f"Manifest does not publish required artifact: {required}")
    return selected


def _download_verified(
    store: MinioObjectStore, artifact: ManifestArtifact, destination: Path
) -> None:
    size, checksum = store.get_file(artifact.object_key, destination)
    if size != artifact.size_bytes:
        raise ValueError(
            f"{artifact.name} size mismatch: expected={artifact.size_bytes}, actual={size}"
        )
    if checksum != artifact.checksum:
        raise ValueError(
            f"{artifact.name} SHA-256 mismatch: "
            f"expected={artifact.checksum}, actual={checksum}"
        )


def _crosswalk_row(line: str) -> tuple[Any, ...]:
    record = json.loads(line)
    if not isinstance(record, dict):
        raise ValueError("Crosswalk row must be a JSON object")
    alias_sources = record.get("alias_sources", {})
    string_ids = record.get("string_ids", [])
    if not isinstance(alias_sources, dict) or not isinstance(string_ids, list):
        raise ValueError("Crosswalk alias_sources/string_ids have invalid types")
    if not all(isinstance(value, str) for value in string_ids):
        raise ValueError("Crosswalk string_ids must contain strings")
    return (
        json.dumps(alias_sources, sort_keys=True, separators=(",", ":"), ensure_ascii=False),
        record.get("mapping_status"),
        record.get("protein_id"),
        record.get("reason_code"),
        string_ids,
        record.get("taxon_id"),
        record.get("uniprot_accession"),
    )


def _rejected_row(line: str) -> tuple[Any, ...]:
    record = json.loads(line)
    if not isinstance(record, dict):
        raise ValueError("Rejected interaction row must be a JSON object")
    return (
        record.get("combined_score"),
        record.get("reason_code"),
        record.get("string_id_a"),
        record.get("string_id_b"),
        record.get("string_release"),
    )


def run_string_spark_staging(
    settings: Settings,
    *,
    manifest_uri: str,
    expected_manifest_sha256: str,
    output_dir: Path,
    sample_limit: int = 10,
) -> SparkStagingSummary:
    """Verify one pinned manifest, stage only its published artifacts, and write Parquet."""
    if sample_limit < 1 or sample_limit > 10_000:
        raise ValueError("sample_limit must be between 1 and 10000")
    if len(expected_manifest_sha256) != 64:
        raise ValueError("expected_manifest_sha256 must be a 64-character SHA-256")
    manifest_key = _object_key_from_uri(manifest_uri, settings.object_storage_bucket)
    store = MinioObjectStore(
        endpoint=settings.object_storage_endpoint,
        bucket=settings.object_storage_bucket,
        access_key=settings.object_storage_access_key,
        secret_key=settings.object_storage_secret_key.get_secret_value(),
        secure=settings.object_storage_secure,
        timeout_seconds=settings.external_request_timeout_seconds,
    )

    # Spark is an optional extra; importing this module does not require it.
    try:
        from pyspark.sql import SparkSession  # type: ignore[import-not-found]
        from pyspark.sql.types import (  # type: ignore[import-not-found]
            ArrayType,
            IntegerType,
            StringType,
            StructField,
            StructType,
        )
    except ImportError as exc:
        raise RuntimeError(
            "PySpark is not installed. Install the optional runtime with: uv sync --extra spark"
        ) from exc

    with TemporaryDirectory(prefix="protein3d-pp17-") as temp_dir:
        root = Path(temp_dir)
        manifest_path = root / "source-manifest.jsonl"
        _manifest_size, manifest_checksum = store.get_file(manifest_key, manifest_path)
        if manifest_checksum != expected_manifest_sha256:
            raise ValueError(
                "Source manifest SHA-256 mismatch: "
                f"expected={expected_manifest_sha256}, actual={manifest_checksum}"
            )
        records = parse_jsonl_manifest(manifest_path)
        artifacts = _select_artifacts(records, expected_bucket=settings.object_storage_bucket)

        local_artifacts: dict[str, Path] = {}
        for name, artifact in artifacts.items():
            local_path = root / f"{name}.{'json' if name == 'quality-report' else 'jsonl'}"
            _download_verified(store, artifact, local_path)
            local_artifacts[name] = local_path

        quality = json.loads(local_artifacts["quality-report"].read_text(encoding="utf-8"))
        if (
            quality.get("source") != "string"
            or str(quality.get("string_release")) != SUPPORTED_STRING_RELEASE
            or quality.get("taxon_id") != 9606
        ):
            raise ValueError("STRING quality report does not match the pinned human release")

        crosswalk_schema = StructType(
            [
                StructField("alias_sources_json", StringType(), False),
                StructField("mapping_status", StringType(), True),
                StructField("protein_id", StringType(), True),
                StructField("reason_code", StringType(), True),
                StructField("string_ids", ArrayType(StringType(), False), False),
                StructField("taxon_id", IntegerType(), True),
                StructField("uniprot_accession", StringType(), True),
            ]
        )
        rejected_schema = StructType(
            [
                StructField("combined_score", IntegerType(), True),
                StructField("reason_code", StringType(), True),
                StructField("string_id_a", StringType(), True),
                StructField("string_id_b", StringType(), True),
                StructField("string_release", StringType(), True),
            ]
        )

        from pyspark.sql.functions import lit  # type: ignore[import-not-found]

        crosswalk_count = 0
        rejected_count = 0
        spark = (
            SparkSession.builder.master("local[*]")
            .appName("protein3d-pp17-string-staging")
            .config("spark.ui.enabled", "false")
            .getOrCreate()
        )
        try:
            crosswalk_rdd = (
                spark.sparkContext.textFile(str(local_artifacts["crosswalk"]))
                .map(_crosswalk_row)
            )
            crosswalk = spark.createDataFrame(crosswalk_rdd, schema=crosswalk_schema).limit(
                sample_limit
            )
            crosswalk_artifact = artifacts["crosswalk"]
            for column, value in {
                "source_manifest_uri": manifest_uri,
                "source_manifest_sha256": manifest_checksum,
                "source_artifact_uri": crosswalk_artifact.uri,
                "source_artifact_sha256": crosswalk_artifact.checksum,
                "source_version": crosswalk_artifact.source_version,
                "source_schema_version": crosswalk_artifact.schema_version,
            }.items():
                crosswalk = crosswalk.withColumn(column, lit(value))
            crosswalk_count = crosswalk.count()
            crosswalk.write.mode("overwrite").parquet(str(output_dir / "string-crosswalk"))

            rejected_count = 0
            if "rejected-interactions" in local_artifacts:
                rejected_rdd = (
                    spark.sparkContext.textFile(str(local_artifacts["rejected-interactions"]))
                    .map(_rejected_row)
                )
                rejected = spark.createDataFrame(rejected_rdd, schema=rejected_schema).limit(
                    sample_limit
                )
                rejected_artifact = artifacts["rejected-interactions"]
                for column, value in {
                    "source_manifest_uri": manifest_uri,
                    "source_manifest_sha256": manifest_checksum,
                    "source_artifact_uri": rejected_artifact.uri,
                    "source_artifact_sha256": rejected_artifact.checksum,
                    "source_version": rejected_artifact.source_version,
                    "source_schema_version": rejected_artifact.schema_version,
                }.items():
                    rejected = rejected.withColumn(column, lit(value))
                rejected_count = rejected.count()
                rejected.write.mode("overwrite").parquet(
                    str(output_dir / "string-rejected-interactions")
                )

            report = {
                "pipeline": "PP-17",
                "manifest_uri": manifest_uri,
                "manifest_sha256": manifest_checksum,
                "source": "string",
                "source_version": SUPPORTED_STRING_RELEASE,
                "sample_limit": sample_limit,
                "crosswalk_rows": crosswalk_count,
                "rejected_rows": rejected_count,
                "validated_interactions": "NOT_PUBLISHED",
                "alphafold": "BLOCKED_UPSTREAM: no AlphaFold artifact manifest",
                "uniprot": "BLOCKED_UPSTREAM: published UniProt object is unavailable",
                "go_annotations": "BLOCKED_UPSTREAM: no GO artifact manifest",
                "artifacts": {
                    name: {
                        "uri": item.uri,
                        "checksum": item.checksum,
                        "size_bytes": item.size_bytes,
                        "status": item.status,
                    }
                    for name, item in sorted(artifacts.items())
                },
            }
            output_dir.mkdir(parents=True, exist_ok=True)
            report_path = output_dir / "pp17-quality-summary.json"
            report_path.write_text(
                json.dumps(report, sort_keys=True, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            shutil.copy2(local_artifacts["quality-report"], output_dir / "string-source-quality.json")
        finally:
            spark.stop()

    return SparkStagingSummary(
        manifest_uri=manifest_uri,
        manifest_sha256=manifest_checksum,
        crosswalk_rows=crosswalk_count,
        rejected_rows=rejected_count,
        output_dir=str(output_dir),
        validated_interactions="NOT_PUBLISHED",
        alphafold="BLOCKED_UPSTREAM",
        uniprot="BLOCKED_UPSTREAM",
        go_annotations="BLOCKED_UPSTREAM",
    )
