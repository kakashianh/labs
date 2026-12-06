"""Manifest-driven, bounded Spark staging for PP-17 validated STRING artifacts."""

from __future__ import annotations

import json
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
            raise ValueError(f"Artifact {name} must have manifest status {expected_status!r}")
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
            f"{artifact.name} SHA-256 mismatch: expected={artifact.checksum}, actual={checksum}"
        )


def _crosswalk_row(line: str) -> tuple[Any, ...]:
    record = json.loads(line)
    if not isinstance(record, dict):
        raise ValueError("INVALID_RECORD_TYPE")
    required = {
        "mapping_status": str,
        "protein_id": str,
        "taxon_id": int,
        "uniprot_accession": str,
    }
    for field, expected_type in required.items():
        if field not in record or record[field] is None:
            raise ValueError("MISSING_REQUIRED_FIELD")
        if expected_type is int:
            if isinstance(record[field], bool) or not isinstance(record[field], int):
                raise TypeError("INVALID_FIELD_TYPE")
        elif not isinstance(record[field], expected_type):
            raise TypeError("INVALID_FIELD_TYPE")
    reason_code = record.get("reason_code")
    if reason_code is not None and not isinstance(reason_code, str):
        raise TypeError("INVALID_FIELD_TYPE")
    alias_sources = record.get("alias_sources", {})
    string_ids = record.get("string_ids", [])
    if not isinstance(alias_sources, dict) or not all(
        isinstance(key, str) for key in alias_sources
    ):
        raise TypeError("INVALID_FIELD_TYPE")
    if not isinstance(string_ids, list) or not all(isinstance(value, str) for value in string_ids):
        raise TypeError("INVALID_FIELD_TYPE")
    return (
        json.dumps(alias_sources, sort_keys=True, separators=(",", ":"), ensure_ascii=False),
        record["mapping_status"],
        record["protein_id"],
        reason_code,
        string_ids,
        record["taxon_id"],
        record["uniprot_accession"],
    )


def _rejected_row(line: str) -> tuple[Any, ...]:
    record = json.loads(line)
    if not isinstance(record, dict):
        raise ValueError("INVALID_RECORD_TYPE")
    required = {
        "combined_score": int,
        "reason_code": str,
        "string_id_a": str,
        "string_id_b": str,
        "string_release": str,
    }
    for field, expected_type in required.items():
        if field not in record or record[field] is None:
            raise ValueError("MISSING_REQUIRED_FIELD")
        if expected_type is int:
            if isinstance(record[field], bool) or not isinstance(record[field], int):
                raise TypeError("INVALID_FIELD_TYPE")
        elif not isinstance(record[field], expected_type):
            raise TypeError("INVALID_FIELD_TYPE")
    return (
        record["combined_score"],
        record["reason_code"],
        record["string_id_a"],
        record["string_id_b"],
        record["string_release"],
    )


def _validation_error(line: str, parser: Any) -> str | None:
    try:
        parser(line)
    except json.JSONDecodeError:
        return "MALFORMED_JSON"
    except TypeError:
        return "INVALID_FIELD_TYPE"
    except ValueError as exc:
        reason = str(exc)
        if reason in {"INVALID_RECORD_TYPE", "MISSING_REQUIRED_FIELD"}:
            return reason
        return "INVALID_RECORD"
    return None


def _quarantine_row(line: str, parser: Any) -> tuple[str, str]:
    reason = _validation_error(line, parser)
    return (line, reason or "INVALID_RECORD")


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
        from pyspark.sql import SparkSession
        from pyspark.sql.types import (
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
                StructField("uniprot_accession", StringType(), False),
                StructField("_source_json", StringType(), False),
            ]
        )
        rejected_schema = StructType(
            [
                StructField("combined_score", IntegerType(), True),
                StructField("reason_code", StringType(), True),
                StructField("string_id_a", StringType(), True),
                StructField("string_id_b", StringType(), True),
                StructField("string_release", StringType(), False),
                StructField("_source_json", StringType(), False),
            ]
        )
        quarantine_schema = StructType(
            [
                StructField("raw_json", StringType(), False),
                StructField("reason_code", StringType(), False),
            ]
        )

        from pyspark.sql.functions import lit

        crosswalk_count = 0
        rejected_count = 0
        crosswalk_quarantined = 0
        rejected_quarantined = 0
        spark = (
            SparkSession.builder.master("local[*]")
            .appName("protein3d-pp17-string-staging")
            .config("spark.ui.enabled", "false")
            .getOrCreate()
        )
        try:
            crosswalk_lines = spark.sparkContext.textFile(str(local_artifacts["crosswalk"]))
            crosswalk_valid_lines = crosswalk_lines.filter(
                lambda line: _validation_error(line, _crosswalk_row) is None
            )
            crosswalk_invalid_lines = crosswalk_lines.filter(
                lambda line: _validation_error(line, _crosswalk_row) is not None
            )
            crosswalk_rdd = crosswalk_valid_lines.map(lambda line: (*_crosswalk_row(line), line))
            crosswalk = (
                spark.createDataFrame(crosswalk_rdd, schema=crosswalk_schema)
                .orderBy("uniprot_accession", "protein_id", "_source_json")
                .limit(sample_limit)
                .drop("_source_json")
            )
            crosswalk_quarantine_rdd = crosswalk_invalid_lines.map(
                lambda line: _quarantine_row(line, _crosswalk_row)
            )
            crosswalk_quarantine = spark.createDataFrame(
                crosswalk_quarantine_rdd, schema=quarantine_schema
            )
            crosswalk_quarantined = crosswalk_quarantine.count()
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
            for column, value in {
                "source_manifest_uri": manifest_uri,
                "source_manifest_sha256": manifest_checksum,
                "source_artifact_uri": crosswalk_artifact.uri,
                "source_artifact_sha256": crosswalk_artifact.checksum,
                "source_version": crosswalk_artifact.source_version,
                "source_schema_version": crosswalk_artifact.schema_version,
            }.items():
                crosswalk_quarantine = crosswalk_quarantine.withColumn(column, lit(value))
            crosswalk_quarantine.write.mode("overwrite").parquet(
                str(output_dir / "string-crosswalk-quarantine")
            )

            rejected_count = 0
            if "rejected-interactions" in local_artifacts:
                rejected_lines = spark.sparkContext.textFile(
                    str(local_artifacts["rejected-interactions"])
                )
                rejected_valid_lines = rejected_lines.filter(
                    lambda line: _validation_error(line, _rejected_row) is None
                )
                rejected_invalid_lines = rejected_lines.filter(
                    lambda line: _validation_error(line, _rejected_row) is not None
                )
                rejected_rdd = rejected_valid_lines.map(lambda line: (*_rejected_row(line), line))
                rejected = (
                    spark.createDataFrame(rejected_rdd, schema=rejected_schema)
                    .orderBy(
                        "string_id_a",
                        "string_id_b",
                        "reason_code",
                        "combined_score",
                        "_source_json",
                    )
                    .limit(sample_limit)
                    .drop("_source_json")
                )
                rejected_quarantine_rdd = rejected_invalid_lines.map(
                    lambda line: _quarantine_row(line, _rejected_row)
                )
                rejected_quarantine = spark.createDataFrame(
                    rejected_quarantine_rdd, schema=quarantine_schema
                )
                rejected_quarantined = rejected_quarantine.count()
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
                for column, value in {
                    "source_manifest_uri": manifest_uri,
                    "source_manifest_sha256": manifest_checksum,
                    "source_artifact_uri": rejected_artifact.uri,
                    "source_artifact_sha256": rejected_artifact.checksum,
                    "source_version": rejected_artifact.source_version,
                    "source_schema_version": rejected_artifact.schema_version,
                }.items():
                    rejected_quarantine = rejected_quarantine.withColumn(column, lit(value))
                rejected_quarantine.write.mode("overwrite").parquet(
                    str(output_dir / "string-rejected-interactions-quarantine")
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
                "crosswalk_quarantined_rows": crosswalk_quarantined,
                "rejected_quarantined_rows": rejected_quarantined,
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
            (output_dir / "string-source-quality.json").write_bytes(
                local_artifacts["quality-report"].read_bytes()
            )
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
