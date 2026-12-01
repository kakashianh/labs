"""Idempotent ingestion-run coordination and validated artifact publication."""

from __future__ import annotations

import hashlib
import json
import re
import tempfile
import uuid
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from protein3d.ingestion.minio_storage import MinioObjectStore
from protein3d.ingestion.raw_zone import atomic_write_chunks
from protein3d.metadata.models import Artifact, DatasetRun, Job
from protein3d.metadata.storage import S3ArtifactStorage


def build_ingestion_idempotency_key(
    *,
    source: str,
    source_version: str,
    dataset_name: str,
    parameters: Mapping[str, Any],
) -> str:
    """Hash the logical ingestion identity, independent of mapping key order."""
    payload = {
        "source": source,
        "source_version": source_version,
        "dataset_name": dataset_name,
        "parameters": parameters,
    }
    canonical = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def get_or_create_ingestion_run(
    session: Session,
    *,
    source: str,
    source_version: str,
    dataset_name: str,
    dataset_type: str,
    parameters: Mapping[str, Any],
) -> tuple[DatasetRun, Job, bool]:
    """Create one run/job per logical ingestion key under a PostgreSQL tx lock.

    The caller owns the transaction. Repeated calls return the existing run and
    never create a second dataset run. A failed/finished run is returned as-is;
    retries must use an explicit attempt parameter to create a new logical run.
    """
    key = build_ingestion_idempotency_key(
        source=source,
        source_version=source_version,
        dataset_name=dataset_name,
        parameters=parameters,
    )
    session.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"), {"key": key})
    existing = session.scalar(select(Job).where(Job.idempotency_key == key))
    if existing is not None:
        if existing.dataset_run_id is None:
            raise RuntimeError("Idempotent ingestion job has no dataset_run_id")
        run = session.get(DatasetRun, existing.dataset_run_id)
        if run is None:
            raise RuntimeError("Idempotent ingestion job references a missing dataset run")
        return run, existing, False

    now = datetime.now(UTC)
    run = DatasetRun(
        dataset_name=dataset_name,
        dataset_type=dataset_type,
        source=source,
        source_version=source_version,
        status="running",
        started_at=now,
        provenance={
            "idempotency_key": key,
            "parameters": dict(parameters),
            "contract_version": "pp16-v1",
        },
    )
    session.add(run)
    session.flush()
    job = Job(
        dataset_run_id=run.dataset_run_id,
        job_type="ingestion",
        status="running",
        idempotency_key=key,
        parameters=dict(parameters),
        started_at=now,
    )
    session.add(job)
    session.flush()
    return run, job, True


def _canonical_jsonl(records: Sequence[Mapping[str, Any]]) -> bytes:
    lines = [
        json.dumps(
            dict(record),
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        )
        for record in records
    ]
    return ("\n".join(lines) + "\n" if lines else "").encode("utf-8")


def _safe_segment(value: str) -> str:
    raw = value.strip()
    if not raw or raw in {".", ".."} or "/" in raw or "\\" in raw:
        raise ValueError("Source and version must be safe non-empty path segments")
    segment = re.sub(r"[^A-Za-z0-9_.-]+", "_", raw)
    if not segment or segment in {".", ".."}:
        raise ValueError("Source and version must be safe non-empty path segments")
    return segment


def _upsert_artifact(
    session: Session,
    *,
    dataset_run_id: uuid.UUID,
    uri: str,
    artifact_format: str,
    content_type: str,
    size_bytes: int,
    checksum: str,
    source_version: str,
) -> Artifact:
    artifact = session.scalar(select(Artifact).where(Artifact.uri == uri))
    if artifact is None:
        artifact = Artifact(
            dataset_run_id=dataset_run_id,
            storage_backend="minio",
            uri=uri,
            artifact_format=artifact_format,
            content_type=content_type,
            size_bytes=size_bytes,
            checksum=checksum,
            checksum_algorithm="sha256",
            source_version=source_version,
        )
        session.add(artifact)
    else:
        if artifact.checksum not in (None, checksum):
            raise RuntimeError(
                f"Immutable artifact URI already exists with another checksum: {uri}"
            )
        artifact.dataset_run_id = dataset_run_id
        artifact.size_bytes = size_bytes
        artifact.checksum = checksum
        artifact.checksum_algorithm = "sha256"
        artifact.content_type = content_type
        artifact.source_version = source_version
    session.flush()
    return artifact


def publish_validated_batch(
    session: Session,
    *,
    object_store: MinioObjectStore,
    bucket: str,
    dataset_run: DatasetRun,
    source: str,
    source_version: str,
    records: Sequence[Mapping[str, Any]],
    quality_report: Mapping[str, Any],
) -> tuple[Artifact, Artifact]:
    """Publish immutable validated JSONL + quality JSON and register both artifacts.

    Uploads use content-addressed keys; DB artifact rows are upserted by their
    unique URI. The transaction is caller-owned and should commit only after this
    function returns successfully. A repeated publication of identical content
    resolves to the same object keys and metadata rows.
    """
    if dataset_run.status not in {"running", "completed"}:
        raise ValueError("Only a running or completed dataset run can publish artifacts")
    if dataset_run.source != source or dataset_run.source_version != source_version:
        raise ValueError("Publication source/version must match the dataset run")

    dataset_bytes = _canonical_jsonl(records)
    if not dataset_bytes:
        raise ValueError("Validated dataset must contain at least one record")
    quality_bytes = (
        json.dumps(
            dict(quality_report),
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        )
        + "\n"
    ).encode("utf-8")
    dataset_hash = hashlib.sha256(dataset_bytes).hexdigest()
    quality_hash = hashlib.sha256(quality_bytes).hexdigest()
    partition = f"validated/{_safe_segment(source)}/version={_safe_segment(source_version)}"
    dataset_key = f"{partition}/dataset-{dataset_hash}.jsonl"
    quality_key = f"{partition}/quality-{quality_hash}.json"
    storage = S3ArtifactStorage(bucket=bucket, prefix="artifacts")
    dataset_uri = storage.uri_for(dataset_key)
    quality_uri = storage.uri_for(quality_key)
    physical_dataset_key = f"artifacts/{dataset_key}"
    physical_quality_key = f"artifacts/{quality_key}"

    with tempfile.TemporaryDirectory(prefix="protein3d-publish-") as directory:
        root = Path(directory)
        dataset_path = root / "dataset.jsonl"
        quality_path = root / "quality.json"
        dataset_integrity = atomic_write_chunks(dataset_path, [dataset_bytes])
        quality_integrity = atomic_write_chunks(quality_path, [quality_bytes])
        object_store.put_file(
            physical_dataset_key,
            dataset_path,
            "application/x-ndjson",
            dataset_integrity.checksum,
        )
        object_store.put_file(
            physical_quality_key,
            quality_path,
            "application/json",
            quality_integrity.checksum,
        )
        for key, expected_size in (
            (physical_dataset_key, dataset_integrity.size_bytes),
            (physical_quality_key, quality_integrity.size_bytes),
        ):
            actual_size = object_store.head_object(key)
            if actual_size != expected_size:
                raise RuntimeError(f"Published object size verification failed for {key}")

    dataset_artifact = _upsert_artifact(
        session,
        dataset_run_id=dataset_run.dataset_run_id,
        uri=dataset_uri,
        artifact_format="jsonl",
        content_type="application/x-ndjson",
        size_bytes=dataset_integrity.size_bytes,
        checksum=dataset_integrity.checksum,
        source_version=source_version,
    )
    quality_artifact = _upsert_artifact(
        session,
        dataset_run_id=dataset_run.dataset_run_id,
        uri=quality_uri,
        artifact_format="json",
        content_type="application/json",
        size_bytes=quality_integrity.size_bytes,
        checksum=quality_integrity.checksum,
        source_version=source_version,
    )

    now = datetime.now(UTC)
    dataset_run.provenance = {
        **dataset_run.provenance,
        "publication": {
            "contract_version": "pp16-v1",
            "published_at": now.isoformat(),
            "record_count": len(records),
            "validated_dataset_uri": dataset_uri,
            "validated_dataset_sha256": dataset_integrity.checksum,
            "quality_report_uri": quality_uri,
            "quality_report_sha256": quality_integrity.checksum,
        },
    }
    dataset_run.status = "completed"
    dataset_run.finished_at = now
    job = session.scalar(
        select(Job)
        .where(Job.dataset_run_id == dataset_run.dataset_run_id)
        .order_by(Job.created_at.desc())
    )
    if job is not None:
        job.status = "succeeded"
        job.finished_at = now
    session.flush()
    return dataset_artifact, quality_artifact
