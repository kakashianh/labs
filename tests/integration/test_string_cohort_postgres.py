from __future__ import annotations

import uuid

import pytest
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session
from testcontainers.postgres import PostgresContainer  # type: ignore[import-untyped]

from protein3d.ingestion.string_crawler import _cohort_snapshot
from protein3d.metadata.models import Base, Protein, ProteinIdMapping


@pytest.mark.integration
def test_cohort_snapshot_uses_only_resolved_uniprot_human_mappings() -> None:
    with PostgresContainer("postgres:17.6-alpine", driver="psycopg") as postgres:
        engine = create_engine(make_url(postgres.get_connection_url()))
        try:
            Base.metadata.create_all(engine)
            with Session(engine) as session, session.begin():
                human_id = uuid.uuid4()
                mouse_id = uuid.uuid4()
                unresolved_id = uuid.uuid4()
                session.add_all(
                    [
                        Protein(
                            protein_id=human_id,
                            canonical_accession="P12345",
                            organism_id="9606",
                            provenance={},
                        ),
                        Protein(
                            protein_id=mouse_id,
                            canonical_accession="Q12345",
                            organism_id="10090",
                            provenance={},
                        ),
                        Protein(
                            protein_id=unresolved_id,
                            canonical_accession="R12345",
                            organism_id="9606",
                            provenance={},
                        ),
                    ]
                )
                session.flush()
                session.add_all(
                    [
                        ProteinIdMapping(
                            protein_id=human_id,
                            source="uniprot",
                            source_id="P12345",
                            source_version="2026_05",
                            mapping_status="resolved",
                        ),
                        ProteinIdMapping(
                            protein_id=mouse_id,
                            source="uniprot",
                            source_id="Q12345",
                            source_version="2026_05",
                            mapping_status="resolved",
                        ),
                        ProteinIdMapping(
                            protein_id=None,
                            source="uniprot",
                            source_id="R12345",
                            source_version="2026_05",
                            mapping_status="unresolved",
                        ),
                    ]
                )

            with Session(engine) as session:
                cohort = _cohort_snapshot(session, 9606, None)
                assert cohort == {"P12345": str(human_id)}
                assert _cohort_snapshot(session, 9606, 1) == {"P12345": str(human_id)}
        finally:
            engine.dispose()
