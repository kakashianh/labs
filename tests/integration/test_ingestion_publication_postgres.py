"""PostgreSQL integration coverage for idempotent run and publication contracts."""

from __future__ import annotations

from pathlib import Path
from typing import cast

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session
from testcontainers.postgres import PostgresContainer  # type: ignore[import-untyped]

from protein3d.ingestion.minio_storage import MinioObjectStore
from protein3d.ingestion.publication import (
    get_or_create_ingestion_run,
    publish_validated_batch,
)
from protein3d.metadata.models import Artifact, Base, DatasetRun, Job


class _MemoryObjectStore:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    def put_file(self, key: str, path: Path, content_type: str, sha256: str) -> None:
        del content_type, sha256
        self.objects[key] = path.read_bytes()

    def head_object(self, key: str) -> int | None:
        value = self.objects.get(key)
        return len(value) if value is not None else None


@pytest.mark.integration
def test_ingestion_run_and_validated_publication_are_idempotent() -> None:
    with PostgresContainer("postgres:17.6-alpine", driver="psycopg") as postgres:
        engine = create_engine(make_url(postgres.get_connection_url()))
        try:
            Base.metadata.create_all(engine)
            object_store = _MemoryObjectStore()
            with Session(engine) as session:
                with session.begin():
                    run, job, created = get_or_create_ingestion_run(
                        session,
                        source="string",
                        source_version="12.5",
                        dataset_name="human-ppi",
                        dataset_type="ppi",
                        parameters={"taxon_id": 9606, "score_threshold": 700},
                    )
                    assert created is True
                    run_id = run.dataset_run_id
                    job_id = job.job_id

                with session.begin():
                    same_run, same_job, created_again = get_or_create_ingestion_run(
                        session,
                        source="string",
                        source_version="12.5",
                        dataset_name="human-ppi",
                        dataset_type="ppi",
                        parameters={"score_threshold": 700, "taxon_id": 9606},
                    )
                    assert created_again is False
                    assert same_run.dataset_run_id == run_id
                    assert same_job.job_id == job_id

                records = [
                    {
                        "source_protein_id": "9606.ENSP000001",
                        "target_protein_id": "9606.ENSP000002",
                        "combined_score": 850,
                    }
                ]
                quality = {"total_records": 1, "accepted_records": 1, "rejected_records": 0}
                with session.begin():
                    current_run = session.get(DatasetRun, run_id)
                    assert current_run is not None
                    dataset_artifact, quality_artifact = publish_validated_batch(
                        session,
                        object_store=cast(MinioObjectStore, object_store),
                        bucket="protein3d-test",
                        dataset_run=current_run,
                        source="string",
                        source_version="12.5",
                        records=records,
                        quality_report=quality,
                    )
                    first_uris = (dataset_artifact.uri, quality_artifact.uri)

                with session.begin():
                    current_run = session.get(DatasetRun, run_id)
                    assert current_run is not None
                    dataset_artifact, quality_artifact = publish_validated_batch(
                        session,
                        object_store=cast(MinioObjectStore, object_store),
                        bucket="protein3d-test",
                        dataset_run=current_run,
                        source="string",
                        source_version="12.5",
                        records=records,
                        quality_report=quality,
                    )
                    assert (dataset_artifact.uri, quality_artifact.uri) == first_uris

                assert session.scalar(select(func.count()).select_from(DatasetRun)) == 1
                assert session.scalar(select(func.count()).select_from(Job)) == 1
                assert session.scalar(select(func.count()).select_from(Artifact)) == 2
                stored_run = session.get(DatasetRun, run_id)
                stored_job = session.get(Job, job_id)
                assert stored_run is not None and stored_run.status == "completed"
                assert stored_job is not None and stored_job.status == "succeeded"
                assert len(object_store.objects) == 2
                assert all(
                    key.startswith("artifacts/validated/string/version=12.5/")
                    for key in object_store.objects
                )
                assert all(uri.startswith("s3://protein3d-test/artifacts/") for uri in first_uris)
        finally:
            engine.dispose()
