from __future__ import annotations

import gzip
import hashlib
import uuid
from pathlib import Path

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session
from testcontainers.postgres import PostgresContainer  # type: ignore[import-untyped]

from protein3d.ingestion.string_identity import UniProtEnsemblEvidence
from protein3d.ingestion.string_identity_validation import run_identity_validation
from protein3d.ingestion.uniprot_live_evidence import LiveEvidenceResult
from protein3d.metadata.models import Base, DatasetRun, Job, Protein, ProteinIdMapping

pytestmark = pytest.mark.integration


def test_identity_validation_uses_read_only_cohort_and_creates_no_ingestion_rows(
    tmp_path: Path,
) -> None:
    accession = "A0A024R161"
    ensembl_id = "ENSP00000363412"
    aliases_file = tmp_path / "9606.protein.aliases.txt.gz"
    with gzip.open(aliases_file, "wt", encoding="utf-8") as stream:
        stream.write(
            "#string_protein_id\talias\tsource\n"
            f"9606.{ensembl_id}\t{accession}\tEnsembl_UniProt\n"
        )
    checksum = hashlib.sha256(aliases_file.read_bytes()).hexdigest()

    def fake_live(
        accessions: list[str], *, timeout_seconds: float
    ) -> tuple[
        dict[str, LiveEvidenceResult],
        dict[str, tuple[UniProtEnsemblEvidence, ...]],
    ]:
        assert accessions == [accession]
        assert timeout_seconds > 0
        result = LiveEvidenceResult(
            accession=accession,
            outcome="verified",
            source_url=f"https://rest.uniprot.org/uniprotkb/{accession}.json",
            retrieved_at="2026-12-04T00:00:00+00:00",
            http_status=200,
            response_sha256="b" * 64,
            primary_accession=accession,
            taxon_id=9606,
            observed_ensembl_ids=(ensembl_id,),
            error=None,
        )
        evidence = (
            UniProtEnsemblEvidence(accession, ensembl_id, 9606, "UniProtKB"),
        )
        return {accession: result}, {accession: evidence}

    with PostgresContainer("postgres:17.6-alpine", driver="psycopg") as postgres:
        engine = create_engine(make_url(postgres.get_connection_url()))
        try:
            Base.metadata.create_all(engine)
            protein_id = uuid.uuid4()
            with Session(engine) as session, session.begin():
                session.add(
                    Protein(
                        protein_id=protein_id,
                        canonical_accession=accession,
                        organism_id="9606",
                        provenance={},
                    )
                )
                session.add(
                    ProteinIdMapping(
                        protein_id=protein_id,
                        source="uniprot",
                        source_id=accession,
                        source_version="2026_04",
                        mapping_status="resolved",
                    )
                )

            with Session(engine) as session:
                before_mappings = session.scalar(
                    select(func.count()).select_from(ProteinIdMapping)
                )
                before_runs = session.scalar(select(func.count()).select_from(DatasetRun))
                before_jobs = session.scalar(select(func.count()).select_from(Job))

            summary = run_identity_validation(
                engine,
                aliases_file=aliases_file,
                expected_aliases_sha256=checksum,
                output_path=tmp_path / "identity-report.jsonl",
                sample_limit=10,
                live_revalidator=fake_live,
            )
            assert summary.verified == 1
            assert summary.failed == 0

            with Session(engine) as session:
                assert session.scalar(
                    select(func.count()).select_from(ProteinIdMapping)
                ) == before_mappings
                assert session.scalar(select(func.count()).select_from(DatasetRun)) == before_runs
                assert session.scalar(select(func.count()).select_from(Job)) == before_jobs
        finally:
            engine.dispose()
