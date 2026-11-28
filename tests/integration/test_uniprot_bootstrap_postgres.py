"""UniProt cohort persistence integration tests using real PostgreSQL migrations."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator
from pathlib import Path
from typing import cast

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session
from testcontainers.postgres import PostgresContainer  # type: ignore[import-untyped]

from protein3d.config import Settings, get_settings
from protein3d.ingestion.minio_storage import MinioObjectStore
from protein3d.ingestion.uniprot import UniProtClient, UniProtPage, UniProtRetryableError
from protein3d.ingestion.uniprot_bootstrap import run_configured_bootstrap
from protein3d.metadata.models import Artifact, DatasetRun, Protein, ProteinIdMapping


class FakeUniProtClient:
    def __init__(self, records: list[dict[str, object]], release: str) -> None:
        self.records = records
        self.release = release

    def iter_pages(self, _proteome: str, sample_limit: int | None = None) -> Iterator[UniProtPage]:
        records = self.records[:sample_limit] if sample_limit is not None else self.records
        raw = json.dumps({"results": self.records}).encode()
        yield UniProtPage(
            records=tuple(records),
            raw_content=raw,
            release=self.release,
            release_date="2026-01-14",
            total_results=len(self.records),
            next_url=None,
        )


class FakeObjectStore:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    def ensure_bucket(self) -> None:
        return None

    def put_file(self, key: str, path: Path, _content_type: str, sha256: str) -> None:
        content = path.read_bytes()
        assert hashlib.sha256(content).hexdigest() == sha256
        self.objects[key] = content

    def head_object(self, key: str) -> int | None:
        content = self.objects.get(key)
        return len(content) if content is not None else None

    def get_file(self, key: str, destination: Path) -> tuple[int, str]:
        content = self.objects[key]
        destination.write_bytes(content)
        return len(content), hashlib.sha256(content).hexdigest()


def _entry(accession: str = "P12345", sequence: str = "ACDE") -> dict[str, object]:
    return {
        "primaryAccession": accession,
        "organism": {"taxonId": 9606},
        "proteinDescription": {"recommendedName": {"fullName": {"value": "Example protein"}}},
        "genes": [{"geneName": {"value": "EXAMPLE"}}],
        "sequence": {"length": len(sequence), "value": sequence},
    }


@pytest.mark.integration
def test_uniprot_bootstrap_is_idempotent_and_reuses_internal_uuid(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    with PostgresContainer("postgres:17.6-alpine", driver="psycopg") as postgres:
        url = make_url(postgres.get_connection_url())
        monkeypatch.setenv("PROTEIN3D_DATABASE_HOST", str(url.host))
        monkeypatch.setenv("PROTEIN3D_DATABASE_PORT", str(url.port))
        monkeypatch.setenv("PROTEIN3D_DATABASE_NAME", str(url.database))
        monkeypatch.setenv("PROTEIN3D_DATABASE_USER", str(url.username))
        monkeypatch.setenv("PROTEIN3D_DATABASE_PASSWORD", str(url.password))
        get_settings.cache_clear()

        cfg = Config("alembic.ini")
        command.upgrade(cfg, "head")
        engine = create_engine(get_settings().database_url)
        store = FakeObjectStore()
        settings = Settings(uniprot_sample_limit=10, uniprot_page_size=500)
        try:
            with Session(engine, expire_on_commit=False) as session:
                first = run_configured_bootstrap(
                    session,
                    settings,
                    tmp_path / "first.jsonl",
                    client=cast(UniProtClient, FakeUniProtClient([_entry()], "2026_01")),
                    object_store=cast(MinioObjectStore, store),
                )
                assert first.inserted == 1
                assert first.mappings_inserted == 1
                protein = session.scalar(
                    select(Protein).where(Protein.canonical_accession == "P12345")
                )
                assert protein is not None
                original_id = protein.protein_id

                second = run_configured_bootstrap(
                    session,
                    settings,
                    tmp_path / "second.jsonl",
                    client=cast(UniProtClient, FakeUniProtClient([_entry()], "2026_01")),
                    object_store=cast(MinioObjectStore, store),
                )
                assert second.inserted == 0
                assert second.unchanged == 1
                assert second.mappings_inserted == 0

                third = run_configured_bootstrap(
                    session,
                    settings,
                    tmp_path / "third.jsonl",
                    client=cast(
                        UniProtClient, FakeUniProtClient([_entry(sequence="ACDF")], "2026_02")
                    ),
                    object_store=cast(MinioObjectStore, store),
                )
                assert third.updated == 1
                assert third.mappings_inserted == 1

                proteins = session.scalars(select(Protein)).all()
                mappings = session.scalars(select(ProteinIdMapping)).all()
                runs = session.scalars(select(DatasetRun)).all()
                artifacts = session.scalars(select(Artifact)).all()
                assert len(proteins) == 1
                assert proteins[0].protein_id == original_id
                assert proteins[0].sequence == "ACDF"
                assert len(mappings) == 2
                assert all(mapping.mapping_status == "resolved" for mapping in mappings)
                assert {mapping.protein_id for mapping in mappings} == {original_id}
                assert len(runs) == 3
                assert all(run.status == "completed" for run in runs)
                assert len(artifacts) == 5
                assert len(store.objects) == 5
                assert (tmp_path / "first.jsonl").exists()
        finally:
            engine.dispose()
            get_settings.cache_clear()


@pytest.mark.integration
def test_uniprot_bootstrap_rejects_out_of_taxonomy_without_mapping(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    with PostgresContainer("postgres:17.6-alpine", driver="psycopg") as postgres:
        url = make_url(postgres.get_connection_url())
        monkeypatch.setenv("PROTEIN3D_DATABASE_HOST", str(url.host))
        monkeypatch.setenv("PROTEIN3D_DATABASE_PORT", str(url.port))
        monkeypatch.setenv("PROTEIN3D_DATABASE_NAME", str(url.database))
        monkeypatch.setenv("PROTEIN3D_DATABASE_USER", str(url.username))
        monkeypatch.setenv("PROTEIN3D_DATABASE_PASSWORD", str(url.password))
        get_settings.cache_clear()
        command.upgrade(Config("alembic.ini"), "head")
        engine = create_engine(get_settings().database_url)
        try:
            record = _entry("Q9Y261")
            record["organism"] = {"taxonId": 10090}
            with Session(engine, expire_on_commit=False) as session:
                summary = run_configured_bootstrap(
                    session,
                    Settings(uniprot_sample_limit=10),
                    tmp_path / "rejected.jsonl",
                    client=cast(UniProtClient, FakeUniProtClient([record], "2026_01")),
                    object_store=cast(MinioObjectStore, FakeObjectStore()),
                )
                assert summary.rejected == 1
                assert summary.inserted == 0
                assert session.scalar(select(Protein)) is None
                assert session.scalar(select(ProteinIdMapping)) is None
                manifest = json.loads((tmp_path / "rejected.jsonl").read_text().splitlines()[0])
                assert manifest["status"] == "rejected"
                assert manifest["reason"] == "out_of_taxonomy"
        finally:
            engine.dispose()
            get_settings.cache_clear()


class FailingAfterFirstPageClient:
    def __init__(self, record: dict[str, object]) -> None:
        self.record = record

    def iter_pages(
        self, _proteome: str, sample_limit: int | None = None
    ) -> Iterator[UniProtPage]:
        raw = json.dumps({"results": [self.record]}).encode()
        yield UniProtPage(
            records=(self.record,),  # type: ignore[arg-type]
            raw_content=raw,
            release="2026_03",
            release_date="2026-03-01",
            total_results=2,
            next_url="https://rest.uniprot.org/uniprotkb/search?cursor=next",
        )
        raise UniProtRetryableError("simulated connection interruption")


@pytest.mark.integration
def test_partial_bootstrap_is_failed_and_can_be_resumed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    with PostgresContainer("postgres:17.6-alpine", driver="psycopg") as postgres:
        url = make_url(postgres.get_connection_url())
        monkeypatch.setenv("PROTEIN3D_DATABASE_HOST", str(url.host))
        monkeypatch.setenv("PROTEIN3D_DATABASE_PORT", str(url.port))
        monkeypatch.setenv("PROTEIN3D_DATABASE_NAME", str(url.database))
        monkeypatch.setenv("PROTEIN3D_DATABASE_USER", str(url.username))
        monkeypatch.setenv("PROTEIN3D_DATABASE_PASSWORD", str(url.password))
        get_settings.cache_clear()
        command.upgrade(Config("alembic.ini"), "head")
        engine = create_engine(get_settings().database_url)
        store = FakeObjectStore()
        settings = Settings(uniprot_sample_limit=10)
        record = _entry("A0A000", "ACDE")
        try:
            with Session(engine, expire_on_commit=False) as session:
                with pytest.raises(UniProtRetryableError, match="interruption"):
                    run_configured_bootstrap(
                        session,
                        settings,
                        tmp_path / "partial.jsonl",
                        client=cast(
                            UniProtClient, FailingAfterFirstPageClient(record)
                        ),
                        object_store=cast(MinioObjectStore, store),
                    )

                runs = session.scalars(
                    select(DatasetRun).order_by(DatasetRun.created_at)
                ).all()
                assert len(runs) == 1
                assert runs[0].status == "failed"
                assert session.scalar(select(Protein)) is not None
                assert session.scalar(select(ProteinIdMapping)) is not None

                resumed = run_configured_bootstrap(
                    session,
                    settings,
                    tmp_path / "resumed.jsonl",
                    client=cast(
                        UniProtClient, FakeUniProtClient([record], "2026_03")
                    ),
                    object_store=cast(MinioObjectStore, store),
                )
                assert resumed.inserted == 0
                assert resumed.unchanged == 1
                assert len(session.scalars(select(Protein)).all()) == 1
                assert len(session.scalars(select(ProteinIdMapping)).all()) == 1
                final_runs = session.scalars(select(DatasetRun)).all()
                assert sorted(run.status for run in final_runs) == ["completed", "failed"]
        finally:
            engine.dispose()
            get_settings.cache_clear()
