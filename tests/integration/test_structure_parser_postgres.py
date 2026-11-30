"""PostgreSQL integration tests for PP-21 validated chain association persistence."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import cast

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, func, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session
from testcontainers.postgres import PostgresContainer  # type: ignore[import-untyped]

from protein3d.config import get_settings
from protein3d.ingestion.minio_storage import MinioObjectStore
from protein3d.metadata.models import (
    Artifact,
    Protein,
    Structure,
    StructureProteinChain,
)
from protein3d.structures.repository import process_structures

SEQUENCE = "ACDEFGHIKLMNPQRSTVWYACDEFGHIKL"
AA1_TO_3 = {
    "A": "ALA",
    "C": "CYS",
    "D": "ASP",
    "E": "GLU",
    "F": "PHE",
    "G": "GLY",
    "H": "HIS",
    "I": "ILE",
    "K": "LYS",
    "L": "LEU",
    "M": "MET",
    "N": "ASN",
    "P": "PRO",
    "Q": "GLN",
    "R": "ARG",
    "S": "SER",
    "T": "THR",
    "V": "VAL",
    "W": "TRP",
    "Y": "TYR",
}


def _mmcif(sequence: str) -> bytes:
    headers = [
        "_atom_site.group_PDB",
        "_atom_site.id",
        "_atom_site.type_symbol",
        "_atom_site.label_atom_id",
        "_atom_site.label_alt_id",
        "_atom_site.label_comp_id",
        "_atom_site.label_asym_id",
        "_atom_site.label_entity_id",
        "_atom_site.label_seq_id",
        "_atom_site.auth_seq_id",
        "_atom_site.auth_comp_id",
        "_atom_site.auth_asym_id",
        "_atom_site.Cartn_x",
        "_atom_site.Cartn_y",
        "_atom_site.Cartn_z",
        "_atom_site.occupancy",
        "_atom_site.B_iso_or_equiv",
        "_atom_site.pdbx_PDB_model_num",
        "_atom_site.pdbx_PDB_ins_code",
    ]
    rows = [
        f"ATOM {index} C CA . {AA1_TO_3[residue]} A 1 {index} {index} "
        f"{AA1_TO_3[residue]} A {index}.0 2.0 3.0 1.0 80.0 1 ."
        for index, residue in enumerate(sequence, start=1)
    ]
    document = "\n".join(
        [
            "data_pp21",
            "loop_",
            "_entity_poly.entity_id",
            "_entity_poly.type",
            "_entity_poly.pdbx_seq_one_letter_code_can",
            f"1 'polypeptide(L)' {sequence}",
            "#",
            "loop_",
            "_struct_asym.id",
            "_struct_asym.entity_id",
            "A 1",
            "#",
            "loop_",
            *headers,
            *rows,
            "#",
        ]
    )
    return document.encode("utf-8")


class FakeObjectStore:
    def __init__(self, objects: dict[str, bytes]) -> None:
        self.objects = objects

    def get_file(self, key: str, destination: Path) -> tuple[int, str]:
        payload = self.objects[key]
        destination.write_bytes(payload)
        return len(payload), hashlib.sha256(payload).hexdigest()


@pytest.mark.integration
def test_parser_revalidates_provisional_rows_and_removes_mismatches(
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
        engine = create_engine(postgres.get_connection_url(), pool_pre_ping=True)
        try:
            good_payload = _mmcif(SEQUENCE)
            bad_payload = _mmcif("W" * len(SEQUENCE))
            good_uri = "s3://protein3d-artifacts/artifacts/pp21/good.cif"
            bad_uri = "s3://protein3d-artifacts/artifacts/pp21/bad.cif"
            with Session(engine, expire_on_commit=False) as session:
                protein = Protein(
                    canonical_accession="Q9TEST1",
                    sequence=SEQUENCE,
                    organism_id="9606",
                )
                other_protein = Protein(
                    canonical_accession="Q9OTHER",
                    sequence="W" * len(SEQUENCE),
                    organism_id="9606",
                )
                session.add_all([protein, other_protein])
                session.flush()
                good = Structure(
                    source="alphafold_db",
                    source_structure_id="AF-PP21-GOOD",
                    source_version="1",
                    structure_format="mmcif",
                    storage_uri=good_uri,
                    metadata_json={"protein_id": str(protein.protein_id), "accession": "Q9TEST1"},
                )
                bad = Structure(
                    source="alphafold_db",
                    source_structure_id="AF-PP21-BAD",
                    source_version="1",
                    structure_format="mmcif",
                    storage_uri=bad_uri,
                    metadata_json={"protein_id": str(protein.protein_id), "accession": "Q9TEST1"},
                )
                conflict_uri = "s3://protein3d-artifacts/artifacts/pp21/conflict.cif"
                conflict = Structure(
                    source="alphafold_db",
                    source_structure_id="AF-PP21-CONFLICT",
                    source_version="1",
                    structure_format="mmcif",
                    storage_uri=conflict_uri,
                    metadata_json={
                        "protein_id": str(protein.protein_id),
                        "accession": "Q9TEST1",
                        "pp21_chain_validation": {"A": {"outcome": "exact_match"}},
                    },
                )
                session.add_all([good, bad, conflict])
                session.flush()
                for structure, uri, payload in (
                    (good, good_uri, good_payload),
                    (bad, bad_uri, bad_payload),
                    (conflict, conflict_uri, good_payload),
                ):
                    session.add(
                        Artifact(
                            storage_backend="minio",
                            uri=uri,
                            artifact_format="mmcif",
                            size_bytes=len(payload),
                            checksum=hashlib.sha256(payload).hexdigest(),
                            checksum_algorithm="sha256",
                        )
                    )
                    session.add(
                        StructureProteinChain(
                            structure_id=structure.structure_id,
                            protein_id=(
                                other_protein.protein_id
                                if structure is conflict
                                else protein.protein_id
                            ),
                            chain_id="A",
                            residue_start=1,
                            residue_end=len(SEQUENCE),
                        )
                    )
                session.commit()

                store = cast(
                    MinioObjectStore,
                    FakeObjectStore(
                        {
                            "artifacts/pp21/good.cif": good_payload,
                            "artifacts/pp21/bad.cif": bad_payload,
                            "artifacts/pp21/conflict.cif": good_payload,
                        }
                    ),
                )
                manifest_path = tmp_path / "pp13-manifest.jsonl"
                manifest_records = [
                    {
                        "source": "alphafold_db",
                        "status": "downloaded",
                        "protein_id": str(protein.protein_id),
                        "model_entity_id": structure.source_structure_id,
                        "source_version": "1",
                        "artifact": {
                            "object_key": f"artifacts/pp21/{name}.cif",
                            "size_bytes": len(payload),
                            "sha256": hashlib.sha256(payload).hexdigest(),
                        },
                    }
                    for structure, name, payload in (
                        (good, "good", good_payload),
                        (bad, "bad", bad_payload),
                        (conflict, "conflict", good_payload),
                    )
                ]
                manifest_path.write_text(
                    "\n".join(json.dumps(record) for record in manifest_records) + "\n",
                    encoding="utf-8",
                )
                results = process_structures(
                    session,
                    object_store=store,
                    bucket="protein3d-artifacts",
                    output_dir=tmp_path / "normalized",
                    manifest_path=manifest_path,
                    limit=10,
                )

                assert len(results) == 3
                good_result = next(
                    item for item in results if item.source_structure_id == "AF-PP21-GOOD"
                )
                bad_result = next(
                    item for item in results if item.source_structure_id == "AF-PP21-BAD"
                )
                conflict_result = next(
                    item for item in results if item.source_structure_id == "AF-PP21-CONFLICT"
                )
                assert good_result.verified_associations == 1
                assert bad_result.mismatching_chains == 1
                assert conflict_result.status == "failed"
                assert "already assigned to another protein" in (conflict_result.reason or "")
                assert (
                    session.scalar(
                        select(func.count())
                        .select_from(StructureProteinChain)
                        .where(StructureProteinChain.structure_id == good.structure_id)
                    )
                    == 1
                )
                assert (
                    session.scalar(
                        select(func.count())
                        .select_from(StructureProteinChain)
                        .where(StructureProteinChain.structure_id == bad.structure_id)
                    )
                    == 0
                )
                assert good.metadata_json["pp21_chain_validation"]["A"]["outcome"] == "exact_match"
                assert bad.metadata_json["pp21_chain_validation"]["A"]["outcome"] == "mismatch"
                conflict_association = session.scalar(
                    select(StructureProteinChain).where(
                        StructureProteinChain.structure_id == conflict.structure_id
                    )
                )
                assert conflict_association is not None
                assert conflict_association.protein_id == other_protein.protein_id

                process_structures(
                    session,
                    object_store=store,
                    bucket="protein3d-artifacts",
                    output_dir=tmp_path / "normalized",
                    manifest_path=manifest_path,
                    limit=10,
                )
                assert (
                    session.scalar(
                        select(func.count())
                        .select_from(StructureProteinChain)
                        .where(StructureProteinChain.structure_id == good.structure_id)
                    )
                    == 1
                )
                assert (tmp_path / "normalized" / f"{good.structure_id}.jsonl").exists()
        finally:
            engine.dispose()
            get_settings.cache_clear()
