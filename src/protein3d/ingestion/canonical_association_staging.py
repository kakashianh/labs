"""PP-18 exact reconciliation from PP-17 STRING staging to canonical protein UUIDs."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any
from uuid import UUID

PRIMARY_SOURCE = "uniprot"
PRIMARY_SOURCE_VERSION = "2026_04"
EXPECTED_QUERY_CONTRACT = "primary_uniprot_mapping_to_canonical_protein_v1"
EXPECTED_SNAPSHOT_SCHEMA = "pp18-primary-uniprot-mapping-snapshot-1.0"
EXPECTED_TAXON_ID = "9606"
IDENTITY_METHOD = "string_crosswalk_to_primary_uniprot_uuid_v1"


def _load_verified_snapshot(
    snapshot_path: Path, manifest_path: Path
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Load a pinned local snapshot and fail closed on manifest/integrity mismatches."""
    payload = snapshot_path.read_bytes()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(manifest, dict):
        raise ValueError("Primary UniProt snapshot manifest must be a JSON object")
    checksum = hashlib.sha256(payload).hexdigest()
    if manifest.get("schema_version") != EXPECTED_SNAPSHOT_SCHEMA:
        raise ValueError("Unsupported primary UniProt snapshot schema")
    if manifest.get("query_contract") != EXPECTED_QUERY_CONTRACT:
        raise ValueError("Unexpected primary UniProt snapshot query contract")
    if str(manifest.get("source", "")).lower() != PRIMARY_SOURCE:
        raise ValueError("Snapshot source must be primary UniProt")
    if str(manifest.get("source_version")) != PRIMARY_SOURCE_VERSION:
        raise ValueError("Unsupported primary UniProt source version")
    if manifest.get("snapshot_sha256") != checksum:
        raise ValueError("Primary UniProt snapshot SHA-256 mismatch")
    if manifest.get("snapshot_size_bytes") != len(payload):
        raise ValueError("Primary UniProt snapshot size mismatch")
    records = [
        json.loads(line)
        for line in payload.decode("utf-8").splitlines()
        if line.strip()
    ]
    if manifest.get("row_count") != len(records):
        raise ValueError("Primary UniProt snapshot row-count mismatch")
    for row in records:
        if not isinstance(row, dict):
            raise ValueError("Primary UniProt snapshot rows must be JSON objects")
        if (
            str(row.get("source", "")).lower() != PRIMARY_SOURCE
            or str(row.get("source_version")) != PRIMARY_SOURCE_VERSION
            or not isinstance(row.get("source_id"), str)
            or not row.get("source_id")
        ):
            raise ValueError("Primary UniProt snapshot contains an invalid identity row")
        if row.get("mapping_status") == "resolved":
            try:
                UUID(str(row.get("protein_id")))
            except (ValueError, TypeError, AttributeError) as exc:
                raise ValueError(
                    "Resolved primary UniProt mapping has an invalid canonical UUID"
                ) from exc
    return records, manifest


def run_canonical_association_staging(
    *,
    crosswalk_dir: Path,
    snapshot_path: Path,
    snapshot_manifest_path: Path,
    output_dir: Path,
    sample_limit: int = 10,
) -> dict[str, Any]:
    """Reconcile PP-17 crosswalk Parquet using a checksum-pinned primary UniProt snapshot."""
    if sample_limit < 1 or sample_limit > 10_000:
        raise ValueError("sample_limit must be between 1 and 10000")
    snapshot_rows, snapshot_manifest = _load_verified_snapshot(
        snapshot_path, snapshot_manifest_path
    )
    snapshot_manifest_sha256 = hashlib.sha256(
        snapshot_manifest_path.read_bytes()
    ).hexdigest()
    pp17_summary_path = crosswalk_dir.parent / "pp17-quality-summary.json"
    if not pp17_summary_path.is_file():
        raise ValueError(f"Missing PP-17 staging quality summary: {pp17_summary_path}")
    pp17_summary = json.loads(pp17_summary_path.read_text(encoding="utf-8"))
    pp17_crosswalk = pp17_summary.get("artifacts", {}).get("crosswalk", {})
    if (
        pp17_summary.get("pipeline") != "PP-17"
        or not pp17_summary.get("manifest_uri")
        or len(str(pp17_summary.get("manifest_sha256", ""))) != 64
        or pp17_crosswalk.get("status") != "validated"
        or not pp17_crosswalk.get("uri")
        or len(str(pp17_crosswalk.get("checksum", ""))) != 64
    ):
        raise ValueError("PP-17 quality summary does not contain verified crosswalk lineage")

    try:
        from pyspark.sql import SparkSession
        from pyspark.sql.functions import (
            col,
            collect_list,
            count,
            element_at,
            explode,
            lit,
            size,
            struct,
            when,
        )
        from pyspark.sql.types import (
            StringType,
            StructField,
            StructType,
        )
    except ImportError as exc:
        raise RuntimeError(
            "PySpark is not installed. Install the optional runtime with: uv sync --extra spark"
        ) from exc

    snapshot_schema = StructType(
        [
            StructField("source", StringType(), False),
            StructField("source_version", StringType(), False),
            StructField("source_id", StringType(), False),
            StructField("mapping_status", StringType(), True),
            StructField("protein_id", StringType(), True),
            StructField("protein_canonical_accession", StringType(), True),
            StructField("organism_id", StringType(), True),
            StructField("mapping_evidence", StringType(), True),
        ]
    )
    spark = (
        SparkSession.builder.master("local[*]")
        .appName("protein3d-pp18-canonical-associations")
        .config("spark.ui.enabled", "false")
        .getOrCreate()
    )
    try:
        crosswalk = spark.read.parquet(str(crosswalk_dir))
        quarantine_dir = crosswalk_dir.parent / "string-crosswalk-quarantine"
        if not quarantine_dir.is_dir():
            raise ValueError(f"Missing PP-17 crosswalk quarantine dataset: {quarantine_dir}")
        quarantine = spark.read.parquet(str(quarantine_dir))
        quarantine_count = quarantine.count()
        if quarantine_count:
            raise ValueError(
                "PP-17 crosswalk contains quarantined rows; resolve the upstream "
                "quarantine contract before canonical association staging"
            )
        required_columns = {
            "mapping_status",
            "protein_id",
            "reason_code",
            "string_ids",
            "taxon_id",
            "uniprot_accession",
            "source_manifest_uri",
            "source_manifest_sha256",
            "source_artifact_uri",
            "source_artifact_sha256",
            "source_schema_version",
            "source_version",
        }
        missing = sorted(required_columns.difference(crosswalk.columns))
        if missing:
            raise ValueError(f"PP-17 crosswalk is missing columns: {','.join(missing)}")

        # The cohort is deliberately bounded and ordered before applying the limit.
        lineage_mismatch = crosswalk.filter(
            col("source_manifest_uri").isNull()
            | (col("source_manifest_uri") != lit(pp17_summary["manifest_uri"]))
            | col("source_manifest_sha256").isNull()
            | (col("source_manifest_sha256") != lit(pp17_summary["manifest_sha256"]))
            | col("source_artifact_uri").isNull()
            | (col("source_artifact_uri") != lit(pp17_crosswalk["uri"]))
            | col("source_artifact_sha256").isNull()
            | (col("source_artifact_sha256") != lit(pp17_crosswalk["checksum"]))
        )
        if lineage_mismatch.limit(1).count():
            raise ValueError("PP-17 crosswalk row lineage does not match its quality summary")
        crosswalk = (
            crosswalk.orderBy("uniprot_accession", "protein_id", "mapping_status")
            .limit(sample_limit)
        )
        mappings = spark.createDataFrame(snapshot_rows, schema=snapshot_schema)
        mapping_groups = mappings.groupBy("source_id").agg(
            count(lit(1)).alias("primary_mapping_count"),
            collect_list(
                struct(
                    col("mapping_status").alias("mapping_status"),
                    col("protein_id").alias("protein_id"),
                    col("protein_canonical_accession").alias("protein_canonical_accession"),
                    col("organism_id").alias("organism_id"),
                    col("mapping_evidence").alias("mapping_evidence"),
                )
            ).alias("primary_mappings"),
        )
        joined = crosswalk.join(
            mapping_groups,
            crosswalk.uniprot_accession == mapping_groups.source_id,
            "left",
        )
        joined = joined.withColumn(
            "_primary", element_at(col("primary_mappings"), 1)
        )
        is_mapped = col("mapping_status") == lit("mapped")
        reason = (
            when(col("mapping_status").isNull(), lit("INVALID_CROSSWALK_RECORD"))
            .when(col("mapping_status") == lit("ambiguous"), lit("SOURCE_MAPPING_AMBIGUOUS"))
            .when(
                ~is_mapped,
                when(col("reason_code").isNotNull(), col("reason_code")).otherwise(
                    lit("SOURCE_MAPPING_UNRESOLVED")
                ),
            )
            .when(col("primary_mapping_count").isNull(), lit("PRIMARY_UNIPROT_MAPPING_NOT_FOUND"))
            .when(col("primary_mapping_count") > 1, lit("PRIMARY_UNIPROT_MAPPING_NOT_UNIQUE"))
            .when(
                col("_primary.mapping_status").isNull()
                | (col("_primary.mapping_status") != lit("resolved")),
                lit("PRIMARY_UNIPROT_MAPPING_NOT_RESOLVED"),
            )
            .when(
                col("_primary.protein_id").isNull(),
                lit("PRIMARY_UNIPROT_MAPPING_NOT_RESOLVED"),
            )
            .when(
                col("_primary.protein_canonical_accession").isNull(),
                lit("CANONICAL_PROTEIN_NOT_FOUND"),
            )
            .when(
                col("_primary.protein_canonical_accession") != col("uniprot_accession"),
                lit("CANONICAL_ACCESSION_MISMATCH"),
            )
            .when(
                col("_primary.organism_id").isNull()
                | (col("_primary.organism_id") != lit(EXPECTED_TAXON_ID)),
                lit("TAXON_MISMATCH"),
            )
            .when(
                col("taxon_id").isNull() | (col("taxon_id") != lit(9606)),
                lit("TAXON_MISMATCH"),
            )
            .when(
                col("source_version") != lit("12.5"),
                lit("SOURCE_VERSION_MISMATCH"),
            )
            .when(
                col("protein_id").isNull()
                | (col("protein_id") != col("_primary.protein_id")),
                lit("CANONICAL_UUID_CONFLICT"),
            )
            .when(
                col("string_ids").isNull() | (size(col("string_ids")) < 1),
                lit("INVALID_CROSSWALK_RECORD"),
            )
            .otherwise(lit("ACCEPTED_EXACT_UNIPROT_UUID_BRIDGE"))
        )
        decisions = (
            joined.withColumn("decision_reason_code", reason)
            .withColumn(
                "decision_status",
                when(
                    col("decision_reason_code") == lit("ACCEPTED_EXACT_UNIPROT_UUID_BRIDGE"),
                    lit("accepted"),
                ).otherwise(lit("unresolved")),
            )
            .withColumn(
                "resolved_protein_id",
                when(
                    col("decision_status") == lit("accepted"),
                    col("_primary.protein_id"),
                ).otherwise(lit(None).cast(StringType())),
            )
            .withColumn("source", lit("string"))
            .withColumn("mapping_snapshot_version", lit(PRIMARY_SOURCE_VERSION))
            .withColumn("mapping_snapshot_sha256", lit(snapshot_manifest["snapshot_sha256"]))
            .withColumn(
                "mapping_snapshot_manifest_sha256", lit(snapshot_manifest_sha256)
            )
            .withColumn("mapping_snapshot_manifest", lit(str(snapshot_manifest_path)))
            .withColumn("identity_method", lit(IDENTITY_METHOD))
            .select(
                "uniprot_accession",
                "string_ids",
                "mapping_status",
                "reason_code",
                "taxon_id",
                "protein_id",
                "resolved_protein_id",
                "decision_status",
                "decision_reason_code",
                "source",
                "source_version",
                "identity_method",
                "mapping_snapshot_version",
                "mapping_snapshot_sha256",
                "mapping_snapshot_manifest_sha256",
                "mapping_snapshot_manifest",
                "source_manifest_uri",
                "source_manifest_sha256",
                "source_artifact_uri",
                "source_artifact_sha256",
                "source_schema_version",
            )
            .orderBy("uniprot_accession", "decision_reason_code")
        )

        duplicate_candidates = (
            decisions.filter(col("decision_status") == lit("accepted"))
            .withColumn("_candidate_source_id", explode(col("string_ids")))
        )
        duplicate_keys = (
            duplicate_candidates.groupBy(
                "source",
                "_candidate_source_id",
                "source_version",
                "resolved_protein_id",
            )
            .count()
            .filter(col("count") > 1)
        )
        duplicate_count = duplicate_keys.count()
        duplicate_accessions = (
            duplicate_candidates.join(
                duplicate_keys.select(
                    "source",
                    "_candidate_source_id",
                    "source_version",
                    "resolved_protein_id",
                ),
                on=[
                    "source",
                    "_candidate_source_id",
                    "source_version",
                    "resolved_protein_id",
                ],
                how="inner",
            )
            .select("uniprot_accession")
            .distinct()
            .withColumn("_duplicate_association", lit(True))
        )
        decisions = (
            decisions.join(duplicate_accessions, on="uniprot_accession", how="left")
            .withColumn(
                "decision_reason_code",
                when(
                    col("_duplicate_association").isNotNull(),
                    lit("DUPLICATE_ASSOCIATION_KEY"),
                ).otherwise(col("decision_reason_code")),
            )
            .withColumn(
                "decision_status",
                when(col("_duplicate_association").isNotNull(), lit("unresolved"))
                .otherwise(col("decision_status")),
            )
            .withColumn(
                "resolved_protein_id",
                when(col("_duplicate_association").isNotNull(), lit(None).cast(StringType()))
                .otherwise(col("resolved_protein_id")),
            )
            .drop("_duplicate_association")
        )
        accepted = (
            decisions.filter(col("decision_status") == lit("accepted"))
            .withColumn("source_id", explode(col("string_ids")))
            .select(
                col("resolved_protein_id").alias("protein_id"),
                "source",
                "source_id",
                "source_version",
                "uniprot_accession",
                "mapping_status",
                "taxon_id",
                "identity_method",
                lit(
                    "Exact STRING crosswalk accession → primary UniProt mapping "
                    "→ existing canonical protein UUID"
                ).alias("mapping_evidence"),
                "source_manifest_uri",
                "source_manifest_sha256",
                "source_artifact_uri",
                "source_artifact_sha256",
                "source_schema_version",
                "mapping_snapshot_version",
                "mapping_snapshot_sha256",
                "mapping_snapshot_manifest_sha256",
                "mapping_snapshot_manifest",
            )
            .orderBy("source_id", "protein_id")
        )

        output_dir.mkdir(parents=True, exist_ok=True)
        association_path = output_dir / "canonical-source-associations"
        decision_path = output_dir / "canonical-association-decisions"
        accepted.write.mode("overwrite").parquet(str(association_path))
        decisions.write.mode("overwrite").parquet(str(decision_path))

        total = decisions.count()
        accepted_count = accepted.count()
        reason_counts = {
            row["decision_reason_code"]: row["count"]
            for row in decisions.groupBy("decision_reason_code").count().collect()
        }
        quality = {
            "pipeline": "PP-18",
            "identity_method": IDENTITY_METHOD,
            "input_crosswalk_rows": total,
            "accepted_association_rows": accepted_count,
            "unresolved_decision_rows": total - decisions.filter(
                col("decision_status") == lit("accepted")
            ).count(),
            "distinct_canonical_protein_ids": accepted.select("protein_id").distinct().count(),
            "duplicate_association_keys": duplicate_count,
            "crosswalk_quarantined_rows": quarantine_count,
            "decision_reason_counts": dict(sorted(reason_counts.items())),
            "string_source_version": "12.5",
            "primary_uniprot_source_version": PRIMARY_SOURCE_VERSION,
            "mapping_snapshot_sha256": snapshot_manifest["snapshot_sha256"],
            "mapping_snapshot_manifest_sha256": snapshot_manifest_sha256,
            "mapping_snapshot_manifest": str(snapshot_manifest_path),
            "pp17_manifest_uri": pp17_summary["manifest_uri"],
            "pp17_manifest_sha256": pp17_summary["manifest_sha256"],
            "pp17_crosswalk_artifact_uri": pp17_crosswalk["uri"],
            "pp17_crosswalk_artifact_sha256": pp17_crosswalk["checksum"],
            "mapping_snapshot_schema_version": snapshot_manifest["schema_version"],
            "crosswalk_staging_dir": str(crosswalk_dir),
            "outputs": {
                "canonical_source_associations": str(association_path),
                "canonical_association_decisions": str(decision_path),
            },
        }
        (output_dir / "pp18-quality-summary.json").write_text(
            json.dumps(quality, sort_keys=True, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        return quality
    finally:
        spark.stop()
