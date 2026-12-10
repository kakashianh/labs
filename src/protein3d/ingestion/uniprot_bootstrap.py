"""Idempotent UniProt Reference Proteome bootstrap into PP-12 metadata."""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from protein3d.config import Settings
from protein3d.ingestion.minio_storage import MinioObjectStore
from protein3d.ingestion.uniprot import (
    UNIPROT_SOURCE,
    UniProtClient,
    UniProtContractError,
    UniProtProtein,
    UniProtRejectedRecord,
    parse_uniprot_entry,
)
from protein3d.metadata.models import (
    Artifact,
    DatasetRun,
    DatasetStatus,
    Job,
    JobStatus,
    Protein,
    ProteinIdMapping,
)
from protein3d.metadata.storage import S3ArtifactStorage

DATASET_NAME = "uniprot_reference_proteome"
JOB_TYPE = "uniprot_reference_proteome_bootstrap"


@dataclass(frozen=True, slots=True)
class BootstrapSummary:
    dataset_run_id: str
    job_id: str
    manifest_path: str
    proteome_accession: str
    taxonomy_id: int
    source_version: str | None
    total_results: int | None
    source_rows: int
    pages: int
    inserted: int
    updated: int
    unchanged: int
    mappings_inserted: int
    mappings_updated: int
    duplicates: int
    rejected: int
    isoforms_skipped: int


def _record_manifest(
    record: dict[str, Any],
    *,
    status: str,
    reason: str | None = None,
    protein_id: uuid.UUID | None = None,
    source_version: str | None = None,
) -> dict[str, Any]:
    return {
        "source": UNIPROT_SOURCE,
        "proteome_accession": record.get("proteome_accession"),
        "taxonomy_id": record.get("taxonomy_id"),
        "source_version": source_version,
        "accession": record.get("accession"),
        "protein_id": str(protein_id) if protein_id else None,
        "status": status,
        "reason": reason,
    }


def _upsert_protein(
    session: Session,
    entry: UniProtProtein,
    *,
    proteome_accession: str,
    source_version: str,
    release_date: str | None,
    retrieved_at: str,
) -> tuple[uuid.UUID, str, str]:
    """Reuse a stable UUID across releases and upsert the versioned mapping."""
    mappings = session.scalars(
        select(ProteinIdMapping).where(
            ProteinIdMapping.source == UNIPROT_SOURCE,
            ProteinIdMapping.source_id == entry.accession,
        )
    ).all()
    resolved_ids = {
        mapping.protein_id
        for mapping in mappings
        if mapping.mapping_status in {"resolved", "merged"} and mapping.protein_id is not None
    }
    if len(resolved_ids) > 1:
        raise UniProtContractError(
            f"Conflicting internal protein identities for UniProt accession {entry.accession}"
        )

    exact_mapping = next(
        (mapping for mapping in mappings if mapping.source_version == source_version),
        None,
    )
    protein_id = next(iter(resolved_ids), None)
    if exact_mapping is not None and exact_mapping.protein_id is not None:
        if protein_id is not None and exact_mapping.protein_id != protein_id:
            raise UniProtContractError(
                f"Versioned mapping conflict for UniProt accession {entry.accession}"
            )
        protein_id = exact_mapping.protein_id

    protein: Protein | None = session.get(Protein, protein_id) if protein_id is not None else None
    created = False
    if protein is None:
        candidates = session.scalars(
            select(Protein).where(Protein.canonical_accession == entry.accession)
        ).all()
        if len(candidates) > 1:
            raise UniProtContractError(
                f"Multiple protein rows already use accession {entry.accession}"
            )
        if candidates:
            protein = candidates[0]
            protein_id = protein.protein_id
        else:
            protein = Protein(
                protein_id=uuid.uuid4(),
                canonical_accession=entry.accession,
                organism_id=str(entry.taxonomy_id),
                sequence=entry.sequence,
                provenance={},
            )
            session.add(protein)
            protein_id = protein.protein_id
            created = True

    if protein_id is None:
        raise UniProtContractError(f"Could not resolve internal UUID for {entry.accession}")

    if protein.organism_id not in (None, str(entry.taxonomy_id)):
        raise UniProtContractError(
            f"Existing protein {protein_id} has taxonomy {protein.organism_id}, "
            f"not {entry.taxonomy_id}"
        )
    if protein.canonical_accession not in (None, entry.accession):
        raise UniProtContractError(
            f"Internal protein {protein_id} is already assigned to another accession"
        )

    changed = False
    if protein.canonical_accession is None:
        protein.canonical_accession = entry.accession
        changed = True
    if protein.organism_id is None:
        protein.organism_id = str(entry.taxonomy_id)
        changed = True
    if entry.sequence is not None and protein.sequence != entry.sequence:
        protein.sequence = entry.sequence
        changed = True

    provenance = dict(protein.provenance or {})
    previous_source = provenance.get("uniprot_reference_proteome")
    source_metadata = dict(previous_source) if isinstance(previous_source, dict) else {}
    same_snapshot = source_metadata.get("source_version") == source_version
    next_source_metadata = {
        **source_metadata,
        "proteome_accession": proteome_accession,
        "taxonomy_id": entry.taxonomy_id,
        "source_version": source_version,
        "release_date": (
            source_metadata.get("release_date", release_date)
            if same_snapshot
            else release_date or source_metadata.get("release_date")
        ),
        "retrieved_at": (
            source_metadata.get("retrieved_at", retrieved_at) if same_snapshot else retrieved_at
        ),
        "protein_name": entry.protein_name or source_metadata.get("protein_name"),
        "gene_names": (
            list(entry.gene_names) if entry.gene_names else source_metadata.get("gene_names", [])
        ),
        "sequence_length": (
            entry.sequence_length
            if entry.sequence_length is not None
            else source_metadata.get("sequence_length")
        ),
    }
    if next_source_metadata != source_metadata:
        provenance["uniprot_reference_proteome"] = next_source_metadata
        protein.provenance = provenance
        changed = True

    mapping_inserted = "unchanged"
    if exact_mapping is None:
        exact_mapping = ProteinIdMapping(
            protein=protein,
            source=UNIPROT_SOURCE,
            source_id=entry.accession,
            source_version=source_version,
            mapping_status="resolved",
            mapping_evidence=(
                f"UniProtKB entry returned by proteome:{proteome_accession}; "
                f"taxonomy_id={entry.taxonomy_id}"
            ),
        )
        session.add(exact_mapping)
        mapping_inserted = "inserted"
    elif (
        exact_mapping.protein_id != protein_id
        or exact_mapping.mapping_status != "resolved"
        or exact_mapping.mapping_evidence is None
    ):
        exact_mapping.protein = protein
        exact_mapping.mapping_status = "resolved"
        exact_mapping.mapping_evidence = (
            f"UniProtKB entry returned by proteome:{proteome_accession}; "
            f"taxonomy_id={entry.taxonomy_id}"
        )
        mapping_inserted = "updated"

    outcome = "inserted" if created else ("updated" if changed else "unchanged")
    return protein_id, outcome, mapping_inserted


def _upsert_artifact(
    session: Session,
    *,
    uri: str,
    dataset_run_id: uuid.UUID | None,
    job_id: uuid.UUID | None,
    artifact_format: str,
    content_type: str,
    size_bytes: int,
    checksum: str,
    source_version: str | None,
) -> None:
    artifact = session.scalar(select(Artifact).where(Artifact.uri == uri))
    if artifact is None:
        artifact = Artifact(
            dataset_run_id=dataset_run_id,
            job_id=job_id,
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
        # Artifact lineage is immutable once assigned. Shared object keys must not
        # silently detach an artifact from the run/job that first registered it.
        if dataset_run_id is not None and artifact.dataset_run_id not in (None, dataset_run_id):
            raise UniProtContractError(
                f"Artifact {uri} is already linked to another dataset run"
            )
        if job_id is not None and artifact.job_id not in (None, job_id):
            raise UniProtContractError(f"Artifact {uri} is already linked to another job")
        if artifact.dataset_run_id is None and dataset_run_id is not None:
            artifact.dataset_run_id = dataset_run_id
        if artifact.job_id is None and job_id is not None:
            artifact.job_id = job_id
        artifact.storage_backend = "minio"
        artifact.artifact_format = artifact_format
        artifact.content_type = content_type
        artifact.size_bytes = size_bytes
        artifact.checksum = checksum
        artifact.checksum_algorithm = "sha256"
        artifact.source_version = source_version


def _upload_bytes(
    content: bytes,
    *,
    object_key: str,
    content_type: str,
    artifact_format: str,
    store: MinioObjectStore,
    storage: S3ArtifactStorage,
    session: Session,
    dataset_run_id: uuid.UUID | None,
    job_id: uuid.UUID | None,
    source_version: str | None,
    temp_root: Path,
) -> tuple[str, str]:
    if not content:
        raise ValueError("Cannot persist an empty UniProt source artifact")
    checksum = hashlib.sha256(content).hexdigest()
    local_path = temp_root / f"{uuid.uuid4().hex}.bin"
    readback_path = temp_root / f"{uuid.uuid4().hex}.readback"
    local_path.write_bytes(content)
    store.put_file(object_key, local_path, content_type, checksum)
    stored_size = store.head_object(object_key)
    if stored_size != len(content):
        raise RuntimeError("MinIO HEAD size mismatch for UniProt raw artifact")
    readback_size, readback_checksum = store.get_file(object_key, readback_path)
    if readback_size != len(content) or readback_checksum != checksum:
        raise RuntimeError("MinIO readback checksum/size mismatch for UniProt raw artifact")
    uri = storage.uri_for(object_key)
    _upsert_artifact(
        session,
        uri=uri,
        dataset_run_id=dataset_run_id,
        job_id=job_id,
        artifact_format=artifact_format,
        content_type=content_type,
        size_bytes=len(content),
        checksum=checksum,
        source_version=source_version,
    )
    local_path.unlink(missing_ok=True)
    readback_path.unlink(missing_ok=True)
    return uri, checksum


def run_configured_bootstrap(
    session: Session,
    settings: Settings,
    manifest_path: Path,
    *,
    sample_limit: int | None = None,
    all_records: bool = False,
    proteome_accession: str | None = None,
    taxonomy_id: int | None = None,
    client: UniProtClient | None = None,
    object_store: MinioObjectStore | None = None,
) -> BootstrapSummary:
    """Download a bounded/full UniProt cohort and persist it with PP-12 contracts."""
    proteome = proteome_accession or settings.uniprot_proteome_accession
    taxon = taxonomy_id if taxonomy_id is not None else settings.uniprot_taxonomy_id
    if all_records and sample_limit is not None:
        raise ValueError("Choose either all_records or sample_limit, not both")
    limit = (
        None
        if all_records
        else (settings.uniprot_sample_limit if sample_limit is None else sample_limit)
    )
    if limit is not None and (limit < 1 or limit > 10_000):
        raise ValueError("sample_limit must be between 1 and 10000 or None for the full proteome")
    if not re.fullmatch(r"UP[0-9]{9}", proteome) or taxon < 1:
        raise ValueError("Invalid proteome accession or taxonomy ID")

    api = client or UniProtClient(
        base_url=settings.uniprot_api_base_url,
        timeout_seconds=settings.external_request_timeout_seconds,
        max_retries=settings.external_max_retries,
        page_size=settings.uniprot_page_size,
    )
    store = object_store or MinioObjectStore(
        endpoint=settings.object_storage_endpoint,
        bucket=settings.object_storage_bucket,
        access_key=settings.object_storage_access_key,
        secret_key=settings.object_storage_secret_key.get_secret_value(),
        secure=settings.object_storage_secure,
        timeout_seconds=settings.external_request_timeout_seconds,
    )
    artifact_storage = S3ArtifactStorage(
        bucket=settings.object_storage_bucket,
        prefix=settings.object_storage_prefix,
    )
    started = datetime.now(UTC)
    retrieved_at = started.isoformat()
    run = DatasetRun(
        dataset_name=DATASET_NAME,
        dataset_type="protein_cohort_bootstrap",
        source=UNIPROT_SOURCE,
        status=DatasetStatus.RUNNING.value,
        started_at=started,
        provenance={
            "proteome_accession": proteome,
            "taxonomy_id": taxon,
            "sample_limit": limit,
            "query": f"proteome:{proteome}",
            "api_base_url": settings.uniprot_api_base_url,
            "retrieved_at": retrieved_at,
        },
    )
    session.add(run)
    session.flush()
    job = Job(
        dataset_run_id=run.dataset_run_id,
        job_type=JOB_TYPE,
        status=JobStatus.RUNNING.value,
        idempotency_key=f"uniprot-reference-proteome:{run.dataset_run_id}",
        parameters={
            "proteome_accession": proteome,
            "taxonomy_id": taxon,
            "sample_limit": limit,
        },
        started_at=started,
    )
    session.add(job)
    session.commit()

    counters = {
        "source_rows": 0,
        "pages": 0,
        "inserted": 0,
        "updated": 0,
        "unchanged": 0,
        "mappings_inserted": 0,
        "mappings_updated": 0,
        "duplicates": 0,
        "rejected": 0,
        "isoforms_skipped": 0,
    }
    seen: dict[str, UniProtProtein] = {}
    total_results: int | None = None
    source_version: str | None = None
    release_date: str | None = None
    raw_pages: list[dict[str, str]] = []
    try:
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        manifest_path.write_text("", encoding="utf-8")
        store.ensure_bucket()
        with TemporaryDirectory(prefix="protein3d-uniprot-") as temp_dir:
            temp_root = Path(temp_dir)
            with manifest_path.open("a", encoding="utf-8") as manifest:
                for page_index, page in enumerate(
                    api.iter_pages(proteome, sample_limit=limit), start=1
                ):
                    if page_index == 1:
                        total_results = page.total_results
                        source_version = page.release
                        release_date = page.release_date
                        if total_results == 0 or not page.records:
                            raise UniProtContractError(
                                f"UniProt returned no entries for proteome {proteome}"
                            )
                    elif page.release != source_version:
                        raise UniProtContractError(
                            "UniProt release header changed or disappeared while paginating"
                        )
                    source_version = source_version or page.release
                    release_date = release_date or page.release_date
                    counters["pages"] += 1
                    counters["source_rows"] += len(page.records)
                    release_key = re.sub(r"[^A-Za-z0-9_.-]", "_", source_version or "unversioned")
                    page_checksum = hashlib.sha256(page.raw_content).hexdigest()
                    # Scope raw pages to this run so every artifact has an
                    # unambiguous DatasetRun/Job owner and retries cannot overwrite
                    # another run's provenance.
                    page_key = (
                        f"raw/uniprot_reference_proteome/{proteome}/"
                        f"{release_key}/runs/{run.dataset_run_id}/pages/"
                        f"page-{page_index:05d}-{page_checksum[:12]}.json"
                    )
                    page_uri, stored_page_checksum = _upload_bytes(
                        page.raw_content,
                        object_key=page_key,
                        content_type="application/json",
                        artifact_format="json",
                        store=store,
                        storage=artifact_storage,
                        session=session,
                        dataset_run_id=run.dataset_run_id,
                        job_id=job.job_id,
                        source_version=source_version,
                        temp_root=temp_root,
                    )
                    raw_pages.append({"uri": page_uri, "sha256": stored_page_checksum})
                    page_manifest: list[dict[str, Any]] = []
                    validated_entries: list[UniProtProtein] = []
                    for raw_record in page.records:
                        raw_accession = raw_record.get("primaryAccession")
                        try:
                            entry = parse_uniprot_entry(raw_record, taxon)
                        except UniProtRejectedRecord as exc:
                            counters["rejected"] += 1
                            if exc.reason == "isoform_accession_not_imported":
                                counters["isoforms_skipped"] += 1
                            page_manifest.append(
                                {
                                    "source": UNIPROT_SOURCE,
                                    "proteome_accession": proteome,
                                    "taxonomy_id": taxon,
                                    "accession": raw_accession,
                                    "protein_id": None,
                                    "status": "rejected",
                                    "reason": exc.reason,
                                    "source_version": source_version,
                                }
                            )
                            continue

                        previous = seen.get(entry.accession)
                        if previous is not None:
                            if previous != entry:
                                raise UniProtContractError(
                                    f"Conflicting duplicate accession {entry.accession}"
                                )
                            counters["duplicates"] += 1
                            page_manifest.append(
                                _record_manifest(
                                    {
                                        "proteome_accession": proteome,
                                        "taxonomy_id": taxon,
                                        "accession": entry.accession,
                                    },
                                    status="duplicate",
                                    source_version=source_version,
                                )
                            )
                            continue
                        seen[entry.accession] = entry
                        validated_entries.append(entry)

                    # Only persist after every source row in this page has been validated.
                    for entry in validated_entries:
                        protein_id, outcome, mapping_outcome = _upsert_protein(
                            session,
                            entry,
                            proteome_accession=proteome,
                            source_version=source_version or "unspecified",
                            release_date=release_date,
                            retrieved_at=retrieved_at,
                        )
                        counters[outcome] += 1
                        if mapping_outcome == "inserted":
                            counters["mappings_inserted"] += 1
                        elif mapping_outcome == "updated":
                            counters["mappings_updated"] += 1
                        page_manifest.append(
                            _record_manifest(
                                {
                                    "proteome_accession": proteome,
                                    "taxonomy_id": taxon,
                                    "accession": entry.accession,
                                },
                                status=outcome,
                                protein_id=protein_id,
                                source_version=source_version,
                            )
                        )
                    session.flush()
                    session.commit()
                    for item in page_manifest:
                        manifest.write(json.dumps(item, sort_keys=True) + "\n")
                    manifest.flush()

            if counters["pages"] == 0 or total_results is None:
                raise UniProtContractError(
                    "UniProt omitted the expected page or X-Total-Results header"
                )
            expected_rows = total_results if limit is None else min(limit, total_results)
            if counters["source_rows"] != expected_rows:
                raise UniProtContractError(
                    "UniProt pagination returned an incomplete cohort sample: "
                    f"fetched {counters['source_rows']} of {expected_rows} expected rows"
                )

            manifest_bytes = manifest_path.read_bytes()
            manifest_key = (
                f"raw/uniprot_reference_proteome/{proteome}/runs/"
                f"{run.dataset_run_id}/manifest.jsonl"
            )
            manifest_uri, manifest_checksum = _upload_bytes(
                manifest_bytes,
                object_key=manifest_key,
                content_type="application/x-ndjson",
                artifact_format="jsonl",
                store=store,
                storage=artifact_storage,
                session=session,
                dataset_run_id=run.dataset_run_id,
                job_id=job.job_id,
                source_version=source_version,
                temp_root=temp_root,
            )

        finished = datetime.now(UTC)
        run.source_version = source_version
        run.status = DatasetStatus.COMPLETED.value
        run.finished_at = finished
        run.provenance = {
            **run.provenance,
            "source_version": source_version,
            "release_date": release_date,
            "total_results": total_results,
            **counters,
            "manifest_path": str(manifest_path),
            "manifest_uri": manifest_uri,
            "manifest_sha256": manifest_checksum,
            "raw_pages": raw_pages,
        }
        job.status = JobStatus.SUCCEEDED.value
        job.finished_at = finished
        session.commit()
    except Exception as exc:
        session.rollback()
        failed_run = session.get(DatasetRun, run.dataset_run_id)
        failed_job = session.get(Job, job.job_id)
        finished = datetime.now(UTC)
        failure_provenance = {
            **(failed_run.provenance if failed_run is not None else {}),
            "source_version": source_version,
            "release_date": release_date,
            "total_results": total_results,
            **counters,
            "manifest_path": str(manifest_path),
            "raw_pages": raw_pages,
            "failure": f"{type(exc).__name__}: {exc}",
        }
        if manifest_path.exists() and manifest_path.stat().st_size > 0:
            try:
                with TemporaryDirectory(prefix="protein3d-uniprot-failed-") as temp_dir:
                    partial_uri, partial_checksum = _upload_bytes(
                        manifest_path.read_bytes(),
                        object_key=(
                            f"raw/uniprot_reference_proteome/{proteome}/runs/"
                            f"{run.dataset_run_id}/manifest.partial.jsonl"
                        ),
                        content_type="application/x-ndjson",
                        artifact_format="jsonl",
                        store=store,
                        storage=artifact_storage,
                        session=session,
                        dataset_run_id=run.dataset_run_id,
                        job_id=job.job_id,
                        source_version=source_version,
                        temp_root=Path(temp_dir),
                    )
                failure_provenance["manifest_uri"] = partial_uri
                failure_provenance["manifest_sha256"] = partial_checksum
            except Exception as manifest_exc:
                session.rollback()
                failed_run = session.get(DatasetRun, run.dataset_run_id)
                failed_job = session.get(Job, job.job_id)
                failure_provenance["manifest_upload_failure"] = (
                    f"{type(manifest_exc).__name__}: {manifest_exc}"
                )

        if failed_run is not None:
            failed_run.source_version = source_version
            failed_run.status = DatasetStatus.FAILED.value
            failed_run.finished_at = finished
            failed_run.provenance = failure_provenance
        if failed_job is not None:
            failed_job.status = JobStatus.FAILED.value
            failed_job.error_summary = f"{type(exc).__name__}: {exc}"
            failed_job.finished_at = finished
        session.commit()
        raise

    return BootstrapSummary(
        dataset_run_id=str(run.dataset_run_id),
        job_id=str(job.job_id),
        manifest_path=str(manifest_path),
        proteome_accession=proteome,
        taxonomy_id=taxon,
        source_version=source_version,
        total_results=total_results,
        **counters,
    )
