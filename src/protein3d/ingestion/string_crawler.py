"""End-to-end STRING bulk ingestion into PP-12/PP-16 contracts."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import sqlite3
import uuid
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from typing import Any, TextIO, cast
from urllib.parse import urlsplit

from sqlalchemy import and_, case, select
from sqlalchemy.orm import Session

from protein3d.config import Settings
from protein3d.ingestion.manifest import (
    ManifestStatus,
    parse_jsonl_manifest,
    write_jsonl_record,
)
from protein3d.ingestion.minio_storage import MinioObjectStore
from protein3d.ingestion.publication import get_or_create_ingestion_run
from protein3d.ingestion.raw_zone import build_raw_object_key, verify_file_integrity
from protein3d.ingestion.string_client import (
    STRING_RELEASE,
    STRING_TAXON_ID,
    DownloadResult,
    build_crosswalk,
    build_download_url,
    canonical_edge_key,
    download_file,
    iter_detailed_interactions,
    iter_ensembl_uniprot_aliases,
    iter_uniprot_aliases,
)
from protein3d.ingestion.uniprot_live_evidence import (
    APPROVED_ENSEMBL_BY_ACCESSION,
    revalidate_approved_accessions,
    verified_string_alias,
)
from protein3d.metadata.models import Artifact, DatasetRun, Job, Protein, ProteinIdMapping
from protein3d.metadata.storage import S3ArtifactStorage

STRING_SOURCE = "string"
DATASET_NAME = "string_human_ppi"
DATASET_TYPE = "ppi_source_ingestion"
JOB_TYPE = "string_bulk_ingestion"
SCHEMA_VERSION = "string-ppi-1.0"
SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")
ALIASES_CHECKSUM_POLICY = "sha256_required_before_upload_and_parse_v1"


def _verify_aliases_checksum(path: Path, expected_sha256: str) -> str:
    """Verify the exact downloaded/restored aliases bytes against a required SHA-256 pin."""
    if not SHA256_PATTERN.fullmatch(expected_sha256):
        raise ValueError("expected_aliases_sha256 must be 64 lowercase hexadecimal characters")
    if not path.is_file():
        raise FileNotFoundError(f"STRING aliases artifact does not exist: {path}")
    actual_sha256 = verify_file_integrity(path).checksum
    if actual_sha256 != expected_sha256:
        raise ValueError(
            f"STRING aliases SHA-256 mismatch: expected={expected_sha256}, actual={actual_sha256}"
        )
    return actual_sha256


@dataclass(frozen=True, slots=True)
class StringCrawlSummary:
    dataset_run_id: str
    job_id: str
    release: str
    taxon_id: int
    cohort_size: int
    mapped_proteins: int
    unresolved_proteins: int
    ambiguous_proteins: int
    source_rows: int
    unique_mapped_interactions: int
    accepted_interactions: int
    below_threshold: int
    out_of_cohort: int
    self_loops: int
    duplicate_observations: int
    manifest_uri: str
    validated_dataset_uri: str | None
    quality_report_uri: str


def _cohort_snapshot(session: Session, taxon_id: int, sample_limit: int | None) -> dict[str, str]:
    """Use PP-15 canonical accessions while preserving each original cohort UUID."""
    resolved = (
        select(ProteinIdMapping.canonical_accession)
        .where(
            ProteinIdMapping.protein_id == Protein.protein_id,
            ProteinIdMapping.source == "uniprot_secondary",
            ProteinIdMapping.mapping_status.in_(("resolved", "merged")),
            ProteinIdMapping.canonical_accession.is_not(None),
        )
        .order_by(ProteinIdMapping.created_at.desc())
        .limit(1)
        .correlate(Protein)
        .scalar_subquery()
    )
    resolution_status = (
        select(ProteinIdMapping.mapping_status)
        .where(
            ProteinIdMapping.protein_id == Protein.protein_id,
            ProteinIdMapping.source == "uniprot_secondary",
        )
        .order_by(ProteinIdMapping.created_at.desc())
        .limit(1)
        .correlate(Protein)
        .scalar_subquery()
    )
    canonical = case(
        (
            resolution_status.in_(("resolved", "merged")),
            resolved,
        ),
        (resolution_status.is_not(None), None),
        else_=Protein.canonical_accession,
    )
    rows = session.execute(
        select(canonical, Protein.protein_id)
        .join(
            ProteinIdMapping,
            and_(
                ProteinIdMapping.protein_id == Protein.protein_id,
                ProteinIdMapping.source == "uniprot",
                ProteinIdMapping.mapping_status == "resolved",
                ProteinIdMapping.source_id == Protein.canonical_accession,
            ),
        )
        .where(Protein.organism_id == str(taxon_id), canonical.is_not(None))
        .distinct()
        .order_by(canonical)
    ).all()
    cohort: dict[str, str] = {}
    for accession, protein_id in rows:
        if accession is None:
            continue
        if accession in cohort and cohort[accession] != str(protein_id):
            raise RuntimeError(f"Conflicting PP-12A/PP-15 cohort identities for {accession}")
        cohort[accession] = str(protein_id)
    if sample_limit is not None:
        if sample_limit < 1:
            raise ValueError("sample_limit must be positive")
        cohort = dict(list(sorted(cohort.items()))[:sample_limit])
    if not cohort:
        raise RuntimeError(
            "No eligible PP-12A proteins found. Run uniprot-bootstrap and uniprot-resolve, "
            f"then verify resolved UniProt mappings for taxonomy_id={taxon_id}."
        )
    return cohort


def _jsonl_write(stream: Any, record: dict[str, Any]) -> None:
    stream.write(
        json.dumps(
            record,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        )
        + "\n"
    )


def _upload_artifact(
    session: Session,
    *,
    store: MinioObjectStore,
    storage: S3ArtifactStorage,
    path: Path,
    object_key: str,
    dataset_run_id: uuid.UUID,
    job_id: uuid.UUID,
    source_version: str,
    content_type: str,
    artifact_format: str,
) -> tuple[str, str, int]:
    integrity = verify_file_integrity(path)
    physical_key = f"{storage.prefix.strip('/')}/{object_key}".strip("/")
    store.put_file(physical_key, path, content_type, integrity.checksum)
    stored_size = store.head_object(physical_key)
    if stored_size != integrity.size_bytes:
        raise RuntimeError(f"MinIO size verification failed for {physical_key}")
    readback_path = path.with_suffix(path.suffix + ".readback")
    try:
        readback_size, readback_checksum = store.get_file(physical_key, readback_path)
        if readback_size != integrity.size_bytes or readback_checksum != integrity.checksum:
            raise RuntimeError(f"MinIO readback checksum verification failed for {physical_key}")
    finally:
        readback_path.unlink(missing_ok=True)
    uri = storage.uri_for(object_key)
    artifact = session.scalar(select(Artifact).where(Artifact.uri == uri))
    if artifact is None:
        artifact = Artifact(
            dataset_run_id=dataset_run_id,
            job_id=job_id,
            storage_backend="minio",
            uri=uri,
            artifact_format=artifact_format,
            content_type=content_type,
            size_bytes=integrity.size_bytes,
            checksum=integrity.checksum,
            checksum_algorithm="sha256",
            source_version=source_version,
        )
        session.add(artifact)
    else:
        if artifact.checksum not in (None, integrity.checksum):
            raise RuntimeError(f"Immutable STRING artifact collision at {uri}")
        artifact.dataset_run_id = dataset_run_id
        artifact.job_id = job_id
        artifact.storage_backend = "minio"
        artifact.artifact_format = artifact_format
        artifact.source_version = source_version
        artifact.size_bytes = integrity.size_bytes
        artifact.checksum = integrity.checksum
        artifact.checksum_algorithm = "sha256"
        artifact.content_type = content_type
    session.flush()
    return uri, integrity.checksum, integrity.size_bytes


def _record_artifact_manifest(
    stream: Any,
    *,
    object_key: str,
    uri: str,
    checksum: str,
    size_bytes: int,
    content_type: str,
    status: ManifestStatus,
    release: str,
    retrieved_at: str,
    parameters: dict[str, Any],
    metadata: dict[str, Any],
) -> None:
    write_jsonl_record(
        stream,
        {
            "source": STRING_SOURCE,
            "source_version": release,
            "status": status.value,
            "retrieved_at": retrieved_at,
            "object_key": object_key,
            "object_uri": uri,
            "checksum": checksum,
            "checksum_algorithm": "sha256",
            "size_bytes": size_bytes,
            "content_type": content_type,
            "reason_codes": (
                ["contains_rejected_records"] if status == ManifestStatus.REJECTED else []
            ),
            "source_parameters": parameters,
            "metadata": metadata,
            "schema_version": "1.0",
        },
    )



def _record_artifact_manifest_once(
    stream: TextIO,
    existing_records: dict[str, str],
    *,
    object_key: str,
    uri: str,
    checksum: str,
    size_bytes: int,
    content_type: str,
    status: ManifestStatus,
    release: str,
    retrieved_at: str,
    parameters: dict[str, Any],
    metadata: dict[str, Any],
) -> None:
    """Append an artifact record without duplicating or changing an existing entry."""
    previous_checksum = existing_records.get(object_key)
    if previous_checksum is not None:
        if previous_checksum != checksum:
            raise RuntimeError(f"Manifest object key has conflicting checksums: {object_key}")
        return
    _record_artifact_manifest(
        stream,
        object_key=object_key,
        uri=uri,
        checksum=checksum,
        size_bytes=size_bytes,
        content_type=content_type,
        status=status,
        release=release,
        retrieved_at=retrieved_at,
        parameters=parameters,
        metadata=metadata,
    )
    existing_records[object_key] = checksum


def _restore_existing_raw_artifact(
    session: Session,
    *,
    store: MinioObjectStore,
    storage: S3ArtifactStorage,
    bucket: str,
    dataset_run_id: uuid.UUID,
    resource: str,
    taxon_id: int,
    url: str,
    destination: Path,
) -> tuple[DownloadResult, Artifact, str] | None:
    """Restore a raw resource from its registered artifact when its checkpoint is missing."""
    artifacts = session.scalars(
        select(Artifact).where(Artifact.dataset_run_id == dataset_run_id)
    ).all()
    expected_name_prefix = f"{taxon_id}.{resource}-"
    candidates = [
        artifact
        for artifact in artifacts
        if PurePosixPath(urlsplit(artifact.uri).path).name.startswith(expected_name_prefix)
    ]
    if not candidates:
        return None
    if len(candidates) != 1:
        raise RuntimeError(f"Multiple registered STRING artifacts found for {resource}")
    artifact = candidates[0]
    if (
        artifact.storage_backend != "minio"
        or artifact.checksum_algorithm != "sha256"
        or artifact.checksum is None
        or not SHA256_PATTERN.fullmatch(artifact.checksum)
        or artifact.size_bytes is None
        or artifact.size_bytes <= 0
    ):
        raise RuntimeError(f"Registered STRING artifact metadata is incomplete for {resource}")

    parsed_uri = urlsplit(artifact.uri)
    if parsed_uri.scheme != "s3" or parsed_uri.netloc != bucket:
        raise RuntimeError(
            f"Registered STRING artifact URI targets an unexpected bucket: {resource}"
        )
    physical_key = parsed_uri.path.lstrip("/")
    prefix = storage.prefix.strip("/")
    if prefix and not physical_key.startswith(f"{prefix}/"):
        raise RuntimeError(
            f"Registered STRING artifact URI is outside the configured prefix: {resource}"
        )
    object_key = physical_key[len(prefix) + 1 :] if prefix else physical_key
    if not object_key:
        raise RuntimeError(f"Registered STRING artifact has an empty object key: {resource}")

    try:
        restored_size, restored_checksum = store.get_file(physical_key, destination)
        if restored_size != artifact.size_bytes or restored_checksum != artifact.checksum:
            raise RuntimeError(
                f"Registered STRING artifact failed integrity verification for {resource}"
            )
    except Exception:
        destination.unlink(missing_ok=True)
        raise
    return (
        DownloadResult(destination, url, restored_size, restored_checksum, 0),
        artifact,
        object_key,
    )


def _register_edge_observation(
    connection: sqlite3.Connection,
    edge_key: str,
    combined_score: int,
    evidence_json: str,
) -> tuple[bool, bool]:
    """Insert a new undirected edge or report a duplicate/conflicting observation."""
    previous = connection.execute(
        "SELECT combined_score, evidence_json FROM seen_edges WHERE edge_key = ?",
        (edge_key,),
    ).fetchone()
    if previous is not None:
        return False, previous != (combined_score, evidence_json)
    connection.execute(
        "INSERT INTO seen_edges(edge_key, combined_score, evidence_json) VALUES (?, ?, ?)",
        (edge_key, combined_score, evidence_json),
    )
    return True, False


def run_string_crawl(
    session: Session,
    settings: Settings,
    manifest_path: Path,
    *,
    release: str = STRING_RELEASE,
    taxon_id: int = STRING_TAXON_ID,
    confidence_threshold: int = 700,
    sample_limit: int | None = None,
    expected_aliases_sha256: str,
    timeout_seconds: float | None = None,
    max_retries: int | None = None,
) -> StringCrawlSummary:
    """Download detailed STRING bulk files and publish an induced cohort subgraph."""
    if not release or any(char not in "0123456789." for char in release):
        raise ValueError("STRING release must be explicitly pinned")
    if taxon_id != STRING_TAXON_ID:
        raise ValueError("This PP-14 implementation is scoped to human taxonomy 9606")
    if not 0 <= confidence_threshold <= 1000:
        raise ValueError("confidence_threshold must be within STRING native 0..1000 scale")
    if not SHA256_PATTERN.fullmatch(expected_aliases_sha256):
        raise ValueError("expected_aliases_sha256 must be 64 lowercase hexadecimal characters")

    cohort = _cohort_snapshot(session, taxon_id, sample_limit)
    cohort_digest = hashlib.sha256(
        json.dumps(cohort, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    live_evidence_results, live_evidence_by_accession = revalidate_approved_accessions(
        list(cohort),
        timeout_seconds=settings.external_request_timeout_seconds,
    )
    live_evidence_fingerprint = {
        accession: {
            "outcome": result.outcome,
            "http_status": result.http_status,
            "response_sha256": result.response_sha256,
            "primary_accession": result.primary_accession,
            "taxon_id": result.taxon_id,
            "observed_ensembl_ids": list(result.observed_ensembl_ids),
            "error": result.error,
        }
        for accession, result in sorted(live_evidence_results.items())
    }
    parameters: dict[str, Any] = {
        "taxon_id": taxon_id,
        "confidence_threshold": confidence_threshold,
        "cohort_size": len(cohort),
        "cohort_snapshot_sha256": cohort_digest,
        "expected_aliases_sha256": expected_aliases_sha256,
        "aliases_checksum_policy": ALIASES_CHECKSUM_POLICY,
        "resources": ["protein.aliases", "protein.links.detailed"],
        "network_type": "functional",
        "mapping_policy": "exact_uniprot_alias_plus_live_verified_ensembl_uniprot",
        "identity_evidence_policy": "uniprotkb_live_exact_xref_v1",
        "live_evidence_fingerprint": live_evidence_fingerprint,
        "edge_scope": "induced_subgraph",
    }
    run, job, created = get_or_create_ingestion_run(
        session,
        source=STRING_SOURCE,
        source_version=release,
        dataset_name=DATASET_NAME,
        dataset_type=DATASET_TYPE,
        parameters=parameters,
    )
    if not created and run.status == "completed":
        provenance = run.provenance
        counts = provenance.get("counts", {})
        artifacts = provenance.get("artifacts", {})
        return StringCrawlSummary(
            dataset_run_id=str(run.dataset_run_id),
            job_id=str(job.job_id),
            release=release,
            taxon_id=taxon_id,
            cohort_size=len(cohort),
            mapped_proteins=int(counts.get("mapped_proteins", 0)),
            unresolved_proteins=int(counts.get("unresolved_proteins", 0)),
            ambiguous_proteins=int(counts.get("ambiguous_proteins", 0)),
            source_rows=int(counts.get("source_rows", 0)),
            unique_mapped_interactions=int(counts.get("unique_mapped_interactions", 0)),
            accepted_interactions=int(counts.get("accepted_interactions", 0)),
            below_threshold=int(counts.get("below_threshold", 0)),
            out_of_cohort=int(counts.get("out_of_cohort", 0)),
            self_loops=int(counts.get("self_loops", 0)),
            duplicate_observations=int(counts.get("duplicate_observations", 0)),
            manifest_uri=str(artifacts.get("manifest_uri", "")),
            validated_dataset_uri=artifacts.get("validated_dataset_uri"),
            quality_report_uri=str(artifacts.get("quality_report_uri", "")),
        )
    run.status = "running"
    run.finished_at = None
    job.job_type = JOB_TYPE
    job.status = "running"
    job.finished_at = None
    job.retry_count += 0 if created else 1
    session.commit()

    store = MinioObjectStore(
        endpoint=settings.object_storage_endpoint,
        bucket=settings.object_storage_bucket,
        access_key=settings.object_storage_access_key,
        secret_key=settings.object_storage_secret_key.get_secret_value(),
        secure=settings.object_storage_secure,
        timeout_seconds=timeout_seconds or settings.external_request_timeout_seconds,
    )
    storage = S3ArtifactStorage(
        bucket=settings.object_storage_bucket,
        prefix=settings.object_storage_prefix,
    )
    retrieved_at = datetime.now(UTC).isoformat()
    retrieved_on = datetime.now(UTC).date()
    timeout = timeout_seconds or settings.external_request_timeout_seconds
    retries = settings.external_max_retries if max_retries is None else max_retries

    manifest_stream: TextIO | None = None
    try:
        store.ensure_bucket()
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix="protein3d-string-") as temp_dir:
            root = Path(temp_dir)
            cache_root = Path("data/cache/string") / release
            cache_root.mkdir(parents=True, exist_ok=True)
            aliases_path = cache_root / "9606.protein.aliases.txt.gz"
            links_path = cache_root / "9606.protein.links.detailed.txt.gz"
            existing_manifest_records: dict[str, str] = {}
            if manifest_path.exists():
                for record in parse_jsonl_manifest(manifest_path):
                    object_key_value = record.get("object_key")
                    checksum_value = record.get("checksum")
                    if (
                        record.get("source") != STRING_SOURCE
                        or record.get("source_version") != release
                        or not isinstance(object_key_value, str)
                        or f"runs/{run.dataset_run_id}/" not in object_key_value
                        or not isinstance(checksum_value, str)
                    ):
                        raise ValueError(
                            "Existing STRING manifest does not belong to this ingestion run"
                        )
                    previous = existing_manifest_records.get(object_key_value)
                    if previous is not None and previous != checksum_value:
                        raise ValueError(
                            "Existing STRING manifest has conflicting checksums: "
                            f"{object_key_value}"
                        )
                    existing_manifest_records[object_key_value] = checksum_value
            manifest_stream = manifest_path.open("a", encoding="utf-8")
            raw_objects: list[dict[str, Any]] = []
            download_results: dict[str, DownloadResult] = {}
            resource_checkpoints = dict(run.provenance.get("resource_checkpoints", {}))
            resource_specs = (
                ("9606.protein.aliases", "protein.aliases", aliases_path),
                ("9606.protein.links.detailed", "protein.links.detailed", links_path),
            )
            for name, resource, destination in resource_specs:
                url = build_download_url(release=release, taxon_id=taxon_id, resource=resource)
                checkpoint = resource_checkpoints.get(resource, {})
                result: DownloadResult | None = None
                recovered_artifact: Artifact | None = None
                recovered_object_key: str | None = None
                if checkpoint.get("status") == "completed":
                    expected_checksum = str(checkpoint["checksum"])
                    if destination.exists():
                        local_integrity = verify_file_integrity(destination)
                        if local_integrity.checksum == expected_checksum:
                            result = DownloadResult(
                                destination,
                                url,
                                local_integrity.size_bytes,
                                local_integrity.checksum,
                                0,
                            )
                    if result is None:
                        checkpoint_key = str(checkpoint["object_key"])
                        physical_key = f"{storage.prefix.strip('/')}/{checkpoint_key}".strip("/")
                        try:
                            restored_size, restored_checksum = store.get_file(
                                physical_key, destination
                            )
                            if restored_checksum == expected_checksum:
                                result = DownloadResult(
                                    destination, url, restored_size, restored_checksum, 0
                                )
                        except Exception:
                            destination.unlink(missing_ok=True)
                        if result is None:
                            destination.unlink(missing_ok=True)
                else:
                    recovered = _restore_existing_raw_artifact(
                        session,
                        store=store,
                        storage=storage,
                        bucket=settings.object_storage_bucket,
                        dataset_run_id=run.dataset_run_id,
                        resource=resource,
                        taxon_id=taxon_id,
                        url=url,
                        destination=destination,
                    )
                    if recovered is not None:
                        result, recovered_artifact, recovered_object_key = recovered
                if result is None:
                    result = download_file(
                        url,
                        destination,
                        timeout_seconds=timeout,
                        max_retries=retries,
                    )
                # Snapshot the alias bytes so the exact verified artifact is also the one
                # uploaded and parsed; do not trust a mutable cache path after verification.
                if resource == "protein.aliases":
                    aliases_snapshot = root / "9606.protein.aliases.txt.gz"
                    shutil.copyfile(result.path, aliases_snapshot)
                    try:
                        snapshot_checksum = _verify_aliases_checksum(
                            aliases_snapshot, expected_aliases_sha256
                        )
                    except ValueError:
                        actual_aliases_sha256 = verify_file_integrity(aliases_snapshot).checksum
                        run.provenance = {
                            **run.provenance,
                            "aliases_checksum_verification": {
                                "status": "mismatch",
                                "expected_sha256": expected_aliases_sha256,
                                "actual_sha256": actual_aliases_sha256,
                            },
                        }
                        session.commit()
                        raise
                    snapshot_integrity = verify_file_integrity(aliases_snapshot)
                    result = DownloadResult(
                        aliases_snapshot,
                        result.url,
                        snapshot_integrity.size_bytes,
                        snapshot_checksum,
                        result.attempts,
                    )
                    run.provenance = {
                        **run.provenance,
                        "aliases_checksum_verification": {
                            "status": "verified",
                            "expected_sha256": expected_aliases_sha256,
                            "actual_sha256": snapshot_checksum,
                        },
                    }
                    session.commit()
                download_results[resource] = result

                if recovered_artifact is not None:
                    if recovered_object_key is None:
                        raise RuntimeError("Recovered STRING artifact is missing its object key")
                    object_key = recovered_object_key
                    uri = recovered_artifact.uri
                    checksum = result.sha256
                    size = result.size_bytes
                else:
                    if (
                        checkpoint.get("status") == "completed"
                        and checkpoint.get("checksum") == result.sha256
                    ):
                        object_key = str(checkpoint["object_key"])
                    else:
                        object_key = f"runs/{run.dataset_run_id}/" + build_raw_object_key(
                            source=STRING_SOURCE,
                            source_version=release,
                            retrieved_on=retrieved_on,
                            logical_name=name,
                            checksum=result.sha256,
                            extension="txtgz",
                        )
                    uri, checksum, size = _upload_artifact(
                        session,
                        store=store,
                        storage=storage,
                        path=result.path,
                        object_key=object_key,
                        dataset_run_id=run.dataset_run_id,
                        job_id=job.job_id,
                        source_version=release,
                        content_type="application/gzip",
                        artifact_format="gzip",
                    )
                resource_checkpoint = {
                    "status": "completed",
                    "object_key": object_key,
                    "uri": uri,
                    "checksum": checksum,
                    "size_bytes": size,
                    "download_url": result.url,
                    "attempts": result.attempts,
                    "completed_at": datetime.now(UTC).isoformat(),
                }
                resource_checkpoints[resource] = resource_checkpoint
                run.provenance = {
                    **run.provenance,
                    "resource_checkpoints": resource_checkpoints,
                }
                session.commit()
                raw_objects.append(
                    {
                        "resource": resource,
                        "object_key": object_key,
                        "uri": uri,
                        "checksum": checksum,
                        "size_bytes": size,
                        "url": result.url,
                        "attempts": result.attempts,
                    }
                )
                _record_artifact_manifest_once(
                    manifest_stream,
                    existing_manifest_records,
                    object_key=object_key,
                    uri=uri,
                    checksum=checksum,
                    size_bytes=size,
                    content_type="application/gzip",
                    status=ManifestStatus.RAW,
                    release=release,
                    retrieved_at=retrieved_at,
                    parameters=parameters,
                    metadata={
                        "resource": resource,
                        "download_url": result.url,
                        "attempts": result.attempts,
                        "checkpoint_status": "completed",
                    },
                )
            aliases_path = download_results["protein.aliases"].path
            links_download = download_results["protein.links.detailed"]

            # Recheck the immutable run-local snapshot immediately before parsing.
            actual_aliases_sha256 = _verify_aliases_checksum(aliases_path, expected_aliases_sha256)
            accepted_aliases = list(iter_uniprot_aliases(aliases_path, taxon_id))
            for string_id, accession, source in iter_ensembl_uniprot_aliases(
                aliases_path, taxon_id
            ):
                evidence = live_evidence_by_accession.get(accession, ())
                if (
                    accession in APPROVED_ENSEMBL_BY_ACCESSION
                    and accession in cohort
                    and verified_string_alias(
                        string_id=string_id,
                        alias=accession,
                        source=source,
                        taxon_id=taxon_id,
                        accession=accession,
                        evidence=evidence,
                    )
                ):
                    accepted_aliases.append((string_id, accession, source))
            crosswalk_rows, string_to_protein, mapping_counts = build_crosswalk(
                cohort, iter(accepted_aliases)
            )
            accession_by_string = {
                string_id: str(row["uniprot_accession"])
                for row in crosswalk_rows
                if row["mapping_status"] == "mapped"
                for string_id in cast(list[str], row["string_ids"])
            }
            crosswalk_path = root / "crosswalk.jsonl"
            with crosswalk_path.open("w", encoding="utf-8") as output:
                for record in crosswalk_rows:
                    _jsonl_write(output, record)

            validated_path = root / "validated-interactions.jsonl"
            rejected_path = root / "rejected-interactions.jsonl"
            edge_counts: Counter[str] = Counter()
            confidence_bands: Counter[str] = Counter()
            edge_index = sqlite3.connect(root / "edge-index.sqlite")
            edge_index.execute(
                "CREATE TABLE seen_edges (edge_key TEXT PRIMARY KEY, "
                "combined_score INTEGER NOT NULL, evidence_json TEXT NOT NULL)"
            )
            with (
                validated_path.open("w", encoding="utf-8") as accepted,
                rejected_path.open("w", encoding="utf-8") as rejected,
            ):
                for interaction in iter_detailed_interactions(links_path):
                    edge_counts["source_rows"] += 1
                    left = string_to_protein.get(interaction.string_id_a)
                    right = string_to_protein.get(interaction.string_id_b)
                    if left is None or right is None:
                        if left is not None or right is not None:
                            edge_counts["out_of_cohort"] += 1
                            _jsonl_write(
                                rejected,
                                {
                                    "reason_code": "OUT_OF_COHORT_ENDPOINT",
                                    "string_id_a": interaction.string_id_a,
                                    "string_id_b": interaction.string_id_b,
                                    "combined_score": interaction.combined_score,
                                    "string_release": release,
                                },
                            )
                        continue
                    if left == right:
                        edge_counts["self_loops"] += 1
                        _jsonl_write(
                            rejected,
                            {
                                "reason_code": "SELF_INTERACTION",
                                "string_id_a": interaction.string_id_a,
                                "string_id_b": interaction.string_id_b,
                                "protein_id": left,
                                "string_release": release,
                            },
                        )
                        continue
                    edge_key = canonical_edge_key(
                        release, taxon_id, interaction.string_id_a, interaction.string_id_b
                    )
                    evidence_json = json.dumps(
                        dict(interaction.evidence_scores), sort_keys=True, separators=(",", ":")
                    )
                    is_new, is_conflicting = _register_edge_observation(
                        edge_index,
                        edge_key,
                        interaction.combined_score,
                        evidence_json,
                    )
                    if not is_new:
                        edge_counts["duplicate_observations"] += 1
                        if is_conflicting:
                            edge_counts["conflicting_duplicate_observations"] += 1
                            _jsonl_write(
                                rejected,
                                {
                                    "reason_code": "CONFLICTING_DUPLICATE_OBSERVATION",
                                    "edge_key": edge_key,
                                    "string_id_a": interaction.string_id_a,
                                    "string_id_b": interaction.string_id_b,
                                },
                            )
                        continue
                    edge_counts["unique_mapped_interactions"] += 1
                    if interaction.combined_score < 400:
                        confidence_bands["0_399"] += 1
                    elif interaction.combined_score < 700:
                        confidence_bands["400_699"] += 1
                    elif interaction.combined_score < 900:
                        confidence_bands["700_899"] += 1
                    else:
                        confidence_bands["900_1000"] += 1
                    if interaction.combined_score < confidence_threshold:
                        edge_counts["below_threshold"] += 1
                        continue
                    edge_counts["accepted_interactions"] += 1
                    first, second = sorted(
                        (
                            (interaction.string_id_a, left),
                            (interaction.string_id_b, right),
                        )
                    )
                    _jsonl_write(
                        accepted,
                        {
                            "schema_version": SCHEMA_VERSION,
                            "taxon_id": taxon_id,
                            "protein_id_a": first[1],
                            "protein_id_b": second[1],
                            "string_id_a": first[0],
                            "string_id_b": second[0],
                            "uniprot_accession_a": accession_by_string[first[0]],
                            "uniprot_accession_b": accession_by_string[second[0]],
                            "combined_score": interaction.combined_score,
                            "evidence_scores": dict(interaction.evidence_scores),
                            "score_scale": "0..1000",
                            "string_release": release,
                            "dataset_run_id": str(run.dataset_run_id),
                            "source_edge_key": edge_key,
                            "source_file_sha256": links_download.sha256,
                        },
                    )

            edge_index.commit()
            edge_index.close()
            quality = {
                "schema_version": SCHEMA_VERSION,
                "source": STRING_SOURCE,
                "string_release": release,
                "taxon_id": taxon_id,
                "confidence_threshold": confidence_threshold,
                "score_scale": "0..1000",
                "cohort_size": len(cohort),
                "mapping": mapping_counts,
                "mapping_coverage": mapping_counts["mapped"] / len(cohort),
                "live_identity_revalidation": {
                    accession: result.to_dict()
                    for accession, result in sorted(live_evidence_results.items())
                },
                "counts": dict(edge_counts),
                "confidence_bands": {
                    band: confidence_bands[band]
                    for band in ("0_399", "400_699", "700_899", "900_1000")
                },
                "cohort_snapshot_sha256": cohort_digest,
                "aliases_artifact_sha256": actual_aliases_sha256,
                "raw_source_files": raw_objects,
                "retrieved_at": retrieved_at,
                "known_limitations": [
                    "STRING functional association is not equivalent to direct physical binding.",
                    "Only exact UniProt aliases are accepted; ambiguous aliases are excluded.",
                    "Below-threshold and out-of-cohort observations remain in immutable raw files.",
                ],
            }
            quality_path = root / "quality-report.json"
            quality_path.write_text(
                json.dumps(quality, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
                + "\n",
                encoding="utf-8",
            )

            output_files: list[tuple[str, Path, str, str, ManifestStatus]] = [
                (
                    "crosswalk",
                    crosswalk_path,
                    "application/x-ndjson",
                    "jsonl",
                    ManifestStatus.VALIDATED,
                ),
                (
                    "validated-interactions",
                    validated_path,
                    "application/x-ndjson",
                    "jsonl",
                    ManifestStatus.VALIDATED,
                ),
                (
                    "rejected-interactions",
                    rejected_path,
                    "application/x-ndjson",
                    "jsonl",
                    ManifestStatus.REJECTED,
                ),
                (
                    "quality-report",
                    quality_path,
                    "application/json",
                    "json",
                    ManifestStatus.VALIDATED,
                ),
            ]
            output_uris: dict[str, str] = {}
            for name, path, content_type, artifact_format, status in output_files:
                integrity = verify_file_integrity(path)
                if integrity.size_bytes == 0:
                    continue
                object_key = (
                    f"runs/{run.dataset_run_id}/validated/{STRING_SOURCE}/"
                    f"version={release}/{name}-{integrity.checksum}."
                    f"{'jsonl' if artifact_format == 'jsonl' else 'json'}"
                )
                uri, checksum, size = _upload_artifact(
                    session,
                    store=store,
                    storage=storage,
                    path=path,
                    object_key=object_key,
                    dataset_run_id=run.dataset_run_id,
                    job_id=job.job_id,
                    source_version=release,
                    content_type=content_type,
                    artifact_format=artifact_format,
                )
                output_uris[name] = uri
                _record_artifact_manifest_once(
                    manifest_stream,
                    existing_manifest_records,
                    object_key=object_key,
                    uri=uri,
                    checksum=checksum,
                    size_bytes=size,
                    content_type=content_type,
                    status=status,
                    release=release,
                    retrieved_at=retrieved_at,
                    parameters=parameters,
                    metadata={"artifact_name": name, "record_counts": dict(edge_counts)},
                )
            manifest_stream.close()

            manifest_integrity = verify_file_integrity(manifest_path)
            manifest_key = (
                f"raw/{STRING_SOURCE}/version={release}/runs/{run.dataset_run_id}/"
                f"manifest-{manifest_integrity.checksum}.jsonl"
            )
            manifest_uri, _, _ = _upload_artifact(
                session,
                store=store,
                storage=storage,
                path=manifest_path,
                object_key=manifest_key,
                dataset_run_id=run.dataset_run_id,
                job_id=job.job_id,
                source_version=release,
                content_type="application/x-ndjson",
                artifact_format="jsonl",
            )

        finished = datetime.now(UTC)
        run.status = "completed"
        run.finished_at = finished
        run.provenance = {
            **run.provenance,
            "retrieved_at": retrieved_at,
            "cohort_snapshot_sha256": cohort_digest,
            "counts": {
                **dict(edge_counts),
                "mapped_proteins": mapping_counts["mapped"],
                "unresolved_proteins": mapping_counts["unresolved"],
                "ambiguous_proteins": mapping_counts["ambiguous"],
            },
            "mapping": mapping_counts,
            "artifacts": {
                **output_uris,
                "validated_dataset_uri": output_uris.get("validated-interactions"),
                "quality_report_uri": output_uris["quality-report"],
                "manifest_uri": manifest_uri,
                "raw_source_files": raw_objects,
            },
            "quality_report": quality,
        }
        job.status = "succeeded"
        job.finished_at = finished
        job.error_summary = None
        session.commit()
        return StringCrawlSummary(
            dataset_run_id=str(run.dataset_run_id),
            job_id=str(job.job_id),
            release=release,
            taxon_id=taxon_id,
            cohort_size=len(cohort),
            mapped_proteins=mapping_counts["mapped"],
            unresolved_proteins=mapping_counts["unresolved"],
            ambiguous_proteins=mapping_counts["ambiguous"],
            source_rows=edge_counts["source_rows"],
            unique_mapped_interactions=edge_counts["unique_mapped_interactions"],
            accepted_interactions=edge_counts["accepted_interactions"],
            below_threshold=edge_counts["below_threshold"],
            out_of_cohort=edge_counts["out_of_cohort"],
            self_loops=edge_counts["self_loops"],
            duplicate_observations=edge_counts["duplicate_observations"],
            manifest_uri=manifest_uri,
            validated_dataset_uri=output_uris.get("validated-interactions"),
            quality_report_uri=output_uris["quality-report"],
        )
    except Exception as exc:
        if manifest_stream is not None and not manifest_stream.closed:
            manifest_stream.close()
        session.rollback()
        failed_run = session.get(DatasetRun, run.dataset_run_id)
        failed_job = session.get(Job, job.job_id)
        if failed_run is not None:
            failed_run.status = "failed"
            failed_run.finished_at = datetime.now(UTC)
        if failed_job is not None:
            failed_job.status = "failed"
            failed_job.error_summary = f"{type(exc).__name__}: {exc}"
            failed_job.finished_at = datetime.now(UTC)
        session.commit()
        raise
