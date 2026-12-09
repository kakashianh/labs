from __future__ import annotations

import gzip
import hashlib
import json
import shutil
import uuid
from collections import Counter
from pathlib import Path

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session
from testcontainers.postgres import PostgresContainer  # type: ignore[import-untyped]

from protein3d.config import Settings
from protein3d.ingestion import string_crawler
from protein3d.ingestion.raw_zone import verify_file_integrity
from protein3d.ingestion.string_client import DownloadResult, StringSourceError
from protein3d.ingestion.string_identity import UniProtEnsemblEvidence
from protein3d.ingestion.uniprot_live_evidence import LiveEvidenceResult
from protein3d.metadata.models import Artifact, Base, DatasetRun, Job, Protein, ProteinIdMapping


class _MemoryMinio:
    objects: dict[str, bytes] = {}

    def __init__(
        self,
        *,
        endpoint: str,
        bucket: str,
        access_key: str,
        secret_key: str,
        secure: bool,
        timeout_seconds: float,
    ) -> None:
        del endpoint, bucket, access_key, secret_key, secure, timeout_seconds

    def ensure_bucket(self) -> None:
        return None

    def put_file(self, key: str, path: Path, content_type: str, sha256: str) -> None:
        del content_type
        payload = path.read_bytes()
        if hashlib.sha256(payload).hexdigest() != sha256:
            raise AssertionError("caller supplied an invalid SHA-256")
        self.objects[key] = payload

    def head_object(self, key: str) -> int | None:
        payload = self.objects.get(key)
        return len(payload) if payload is not None else None

    def get_file(self, key: str, destination: Path) -> tuple[int, str]:
        payload = self.objects[key]
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(payload)
        return len(payload), hashlib.sha256(payload).hexdigest()


def _write_gzip(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt", encoding="utf-8") as output:
        output.write(text)


@pytest.mark.integration
def test_string_run_checkpoints_resume_and_rerun_idempotently(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    aliases_source = tmp_path / "fixtures" / "aliases.txt.gz"
    links_source = tmp_path / "fixtures" / "links.txt.gz"
    _write_gzip(
        aliases_source,
        "#string_protein_id\talias\tsource\n"
        "9606.ENSP00000363412\tA0A024R161\tEnsembl_UniProt\n"
        "9606.ENSP0002\tQ12345\tUniProt_AC\n",
    )
    _write_gzip(
        links_source,
        "#protein1\tprotein2\tneighborhood\tfusion\tcooccurence\tcoexpression\texperimental\tdatabase\ttextmining\tcombined_score\n"
        "9606.ENSP00000363412\t9606.ENSP0002\t1\t2\t3\t4\t5\t6\t7\t850\n"
        "9606.ENSP00000363412\t9606.ENSP9999\t1\t2\t3\t4\t5\t6\t7\t900\n",
    )

    expected_aliases_sha256 = hashlib.sha256(aliases_source.read_bytes()).hexdigest()
    download_calls: Counter[str] = Counter()

    def fake_download(
        url: str,
        destination: Path,
        *,
        timeout_seconds: float = 60.0,
        max_retries: int = 3,
        max_bytes: int = 5_000_000_000,
        user_agent: str = "test",
        backoff_seconds: float = 1.0,
    ) -> DownloadResult:
        del timeout_seconds, max_retries, max_bytes, user_agent, backoff_seconds
        resource = "aliases" if "protein.aliases" in url else "links"
        download_calls[resource] += 1
        if resource == "links" and download_calls[resource] == 1:
            raise StringSourceError("simulated interruption after aliases checkpoint")
        source = aliases_source if resource == "aliases" else links_source
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)
        integrity = verify_file_integrity(destination)
        return DownloadResult(destination, url, integrity.size_bytes, integrity.checksum, 1)

    def fake_live_revalidation(
        accessions: list[str], *, timeout_seconds: float
    ) -> tuple[dict[str, LiveEvidenceResult], dict[str, tuple[UniProtEnsemblEvidence, ...]]]:
        assert "A0A024R161" in accessions
        assert timeout_seconds > 0
        result = LiveEvidenceResult(
            accession="A0A024R161",
            outcome="verified",
            source_url="https://rest.uniprot.org/uniprotkb/A0A024R161.json",
            retrieved_at="2026-12-04T00:00:00+00:00",
            http_status=200,
            response_sha256="a" * 64,
            primary_accession="A0A024R161",
            taxon_id=9606,
            observed_ensembl_ids=("ENSP00000363412",),
            error=None,
        )
        evidence = (UniProtEnsemblEvidence("A0A024R161", "ENSP00000363412", 9606, "UniProtKB"),)
        return {"A0A024R161": result}, {"A0A024R161": evidence}

    monkeypatch.setattr(string_crawler, "MinioObjectStore", _MemoryMinio)
    monkeypatch.setattr(string_crawler, "download_file", fake_download)
    monkeypatch.setattr(string_crawler, "revalidate_approved_accessions", fake_live_revalidation)
    _MemoryMinio.objects = {}

    with PostgresContainer("postgres:17.6-alpine", driver="psycopg") as postgres:
        engine = create_engine(make_url(postgres.get_connection_url()))
        try:
            Base.metadata.create_all(engine)
            with Session(engine) as session:
                protein_a = uuid.uuid4()
                protein_b = uuid.uuid4()
                with session.begin():
                    session.add_all(
                        [
                            Protein(
                                protein_id=protein_a,
                                canonical_accession="A0A024R161",
                                organism_id="9606",
                                provenance={},
                            ),
                            Protein(
                                protein_id=protein_b,
                                canonical_accession="Q12345",
                                organism_id="9606",
                                provenance={},
                            ),
                        ]
                    )
                    session.flush()
                    session.add_all(
                        [
                            ProteinIdMapping(
                                protein_id=protein_a,
                                source="uniprot",
                                source_id="A0A024R161",
                                source_version="2026_05",
                                mapping_status="resolved",
                            ),
                            ProteinIdMapping(
                                protein_id=protein_b,
                                source="uniprot",
                                source_id="Q12345",
                                source_version="2026_05",
                                mapping_status="resolved",
                            ),
                        ]
                    )

                settings = Settings()
                manifest_path = tmp_path / "manifests" / "string-run.jsonl"

                # A changed alias artifact must fail before upload or links download.
                with pytest.raises(ValueError, match="SHA-256 mismatch"):
                    string_crawler.run_string_crawl(
                        session,
                        settings,
                        manifest_path,
                        sample_limit=None,
                        expected_aliases_sha256="0" * 64,
                    )
                assert _MemoryMinio.objects == {}
                assert download_calls == {"aliases": 1}
                mismatch_run = session.scalar(select(DatasetRun))
                assert mismatch_run is not None and mismatch_run.status == "failed"
                assert mismatch_run.provenance["parameters"]["expected_aliases_sha256"] == "0" * 64
                assert mismatch_run.provenance["aliases_checksum_verification"] == {
                    "status": "mismatch",
                    "expected_sha256": "0" * 64,
                    "actual_sha256": expected_aliases_sha256,
                }
                # The failed bytes remain quarantined in cache; explicitly remove them before
                # the next controlled attempt rather than silently substituting another artifact.
                (tmp_path / "data/cache/string/12.5/9606.protein.aliases.txt.gz").unlink()

                with pytest.raises(StringSourceError, match="simulated interruption"):
                    string_crawler.run_string_crawl(
                        session,
                        settings,
                        manifest_path,
                        sample_limit=None,
                        expected_aliases_sha256=expected_aliases_sha256,
                    )

                failed_run = next(
                    item
                    for item in session.scalars(select(DatasetRun)).all()
                    if (
                        item.provenance["parameters"]["expected_aliases_sha256"]
                        == expected_aliases_sha256
                    )
                )
                assert failed_run.status == "failed"
                checkpoints = failed_run.provenance["resource_checkpoints"]
                assert checkpoints["protein.aliases"]["status"] == "completed"
                assert "protein.links.detailed" not in checkpoints
                (tmp_path / "data/cache/string/12.5/9606.protein.aliases.txt.gz").unlink()

                # Model the crash window after links upload/Artifact registration but before
                # the resource checkpoint is committed to DatasetRun.provenance.
                failed_job = session.scalar(
                    select(Job).where(Job.dataset_run_id == failed_run.dataset_run_id)
                )
                assert failed_job is not None
                links_integrity = verify_file_integrity(links_source)
                links_object_key = (
                    f"runs/{failed_run.dataset_run_id}/raw/string/version=12.5/"
                    f"date=2026-12-09/9606.protein.links.detailed-"
                    f"{links_integrity.checksum[:16]}.txtgz"
                )
                links_physical_key = (
                    f"{settings.object_storage_prefix.strip('/')}/{links_object_key}"
                )
                _MemoryMinio.objects[links_physical_key] = links_source.read_bytes()
                session.add(
                    Artifact(
                        dataset_run_id=failed_run.dataset_run_id,
                        job_id=failed_job.job_id,
                        storage_backend="minio",
                        uri=(
                            f"s3://{settings.object_storage_bucket}/"
                            f"{links_physical_key}"
                        ),
                        artifact_format="gzip",
                        content_type="application/gzip",
                        size_bytes=links_integrity.size_bytes,
                        checksum=links_integrity.checksum,
                        checksum_algorithm="sha256",
                        source_version="12.5",
                    )
                )
                session.commit()
                manifest_before_resume = manifest_path.read_text(encoding="utf-8")
                assert manifest_before_resume.count("\n") == 1

                summary = string_crawler.run_string_crawl(
                    session,
                    settings,
                    manifest_path,
                    sample_limit=None,
                    expected_aliases_sha256=expected_aliases_sha256,
                )
                assert summary.cohort_size == 2
                assert summary.mapped_proteins == 2
                assert summary.accepted_interactions == 1
                assert summary.out_of_cohort == 1
                assert download_calls == {"aliases": 2, "links": 1}
                assert summary.validated_dataset_uri is not None
                assert summary.manifest_uri.endswith(".jsonl")
                manifest_after_resume = manifest_path.read_text(encoding="utf-8")
                assert manifest_after_resume.startswith(manifest_before_resume)
                manifest_records = [
                    json.loads(line)
                    for line in manifest_path.read_text(encoding="utf-8").splitlines()
                    if line.strip()
                ]
                raw_resource_records = [
                    record
                    for record in manifest_records
                    if record.get("metadata", {}).get("resource")
                ]
                assert sorted(
                    record["metadata"]["resource"] for record in raw_resource_records
                ) == ["protein.aliases", "protein.links.detailed"]
                quality_payload = next(
                    payload
                    for key, payload in _MemoryMinio.objects.items()
                    if "/quality-report-" in key
                )
                quality_report = json.loads(quality_payload)
                assert (
                    quality_report["live_identity_revalidation"]["A0A024R161"]["outcome"]
                    == "verified"
                )
                crosswalk_payload = next(
                    payload for key, payload in _MemoryMinio.objects.items() if "/crosswalk-" in key
                )
                crosswalk_rows = [
                    json.loads(line) for line in crosswalk_payload.decode().splitlines()
                ]
                approved_row = next(
                    row for row in crosswalk_rows if row["uniprot_accession"] == "A0A024R161"
                )
                assert approved_row["mapping_status"] == "mapped"
                assert approved_row["alias_sources"]["9606.ENSP00000363412"] == ["Ensembl_UniProt"]

                object_count = len(_MemoryMinio.objects)
                second_summary = string_crawler.run_string_crawl(
                    session,
                    settings,
                    manifest_path,
                    sample_limit=None,
                    expected_aliases_sha256=expected_aliases_sha256,
                )
                assert second_summary == summary
                assert len(_MemoryMinio.objects) == object_count
                assert download_calls == {"aliases": 2, "links": 2}

                assert session.scalar(select(func.count()).select_from(DatasetRun)) == 2
                assert session.scalar(select(func.count()).select_from(Job)) == 2
                assert session.scalar(select(func.count()).select_from(Artifact)) == 7
                completed_run = next(
                    item
                    for item in session.scalars(select(DatasetRun)).all()
                    if item.status == "completed"
                )
                completed_job = session.scalar(
                    select(Job).where(Job.dataset_run_id == completed_run.dataset_run_id)
                )
                assert completed_run is not None and completed_run.status == "completed"
                assert (
                    completed_run.provenance["parameters"]["expected_aliases_sha256"]
                    == expected_aliases_sha256
                )
                assert (
                    completed_run.provenance["parameters"]["aliases_checksum_policy"]
                    == string_crawler.ALIASES_CHECKSUM_POLICY
                )
                assert completed_run.provenance["aliases_checksum_verification"] == {
                    "status": "verified",
                    "expected_sha256": expected_aliases_sha256,
                    "actual_sha256": expected_aliases_sha256,
                }
                assert completed_job is not None and completed_job.status == "succeeded"
                assert all(
                    checkpoint["status"] == "completed"
                    for checkpoint in completed_run.provenance["resource_checkpoints"].values()
                )
                assert all(key.startswith("artifacts/") for key in _MemoryMinio.objects)
        finally:
            engine.dispose()
