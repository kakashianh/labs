"""PP-21 orchestration and transactional persistence for parsed structures."""

from __future__ import annotations

import json
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.orm import Session

from protein3d.ingestion.minio_storage import MinioObjectStore
from protein3d.metadata.models import (
    Artifact,
    Protein,
    ProteinIdMapping,
    Structure,
    StructureProteinChain,
)
from protein3d.structures.mmcif import (
    PARSER_VERSION,
    ChainValidation,
    ParsedChain,
    normalized_chain_record,
    parse_mmcif,
    validate_chain_sequence,
    write_jsonl,
)


class StructureProcessingError(RuntimeError):
    """A structure cannot be safely parsed or associated."""


@dataclass(frozen=True, slots=True)
class StructureResult:
    structure_id: str
    source_structure_id: str
    status: str
    parsed_chains: int
    verified_associations: int
    ambiguous_chains: int
    mismatching_chains: int
    output_path: str | None
    reason: str | None = None


def _expected_protein(session: Session, structure: Structure) -> Protein:
    metadata = structure.metadata_json
    raw_id = metadata.get("protein_id")
    protein: Protein | None = None
    if raw_id:
        try:
            protein = session.get(Protein, uuid.UUID(str(raw_id)))
        except ValueError:
            protein = None
    if protein is None:
        accession = metadata.get("accession")
        if accession:
            protein = session.scalar(
                select(Protein)
                .join(ProteinIdMapping, ProteinIdMapping.protein_id == Protein.protein_id)
                .where(
                    ProteinIdMapping.source == "uniprot",
                    ProteinIdMapping.source_id == str(accession),
                    ProteinIdMapping.mapping_status == "resolved",
                )
            )
    if protein is None or not protein.sequence:
        raise StructureProcessingError(
            f"Cannot resolve a canonical protein sequence for structure {structure.structure_id}"
        )
    return protein


def process_structure(
    session: Session,
    structure: Structure,
    *,
    object_store: MinioObjectStore,
    bucket: str,
    output_dir: Path,
    manifest_artifact: dict[str, Any],
) -> StructureResult:
    """Parse, validate and persist one manifest-validated structure."""
    if structure.structure_format.lower() not in {"mmcif", "cif"}:
        raise StructureProcessingError(
            f"Unsupported structure format {structure.structure_format!r}"
        )
    protein = _expected_protein(session, structure)
    with tempfile.TemporaryDirectory(prefix="protein3d-pp21-") as temp_dir:
        local_path = Path(temp_dir) / f"{structure.structure_id}.cif"
        parsed_uri = urlsplit(structure.storage_uri)
        object_key = parsed_uri.path.lstrip("/")
        if parsed_uri.scheme != "s3" or parsed_uri.netloc != bucket:
            raise StructureProcessingError("Structure URI does not match configured bucket")
        manifest_key = str(manifest_artifact.get("object_key") or "")
        if not manifest_key or (
            object_key != manifest_key and not object_key.endswith("/" + manifest_key)
        ):
            raise StructureProcessingError("Structure object key differs from validated manifest")
        size, checksum = object_store.get_file(object_key, local_path)
        if manifest_artifact.get("sha256") != checksum:
            raise StructureProcessingError(
                "Structure object SHA-256 differs from validated manifest"
            )
        if manifest_artifact.get("size_bytes") != size:
            raise StructureProcessingError("Structure object size differs from validated manifest")
        artifact = session.scalar(select(Artifact).where(Artifact.uri == structure.storage_uri))
        if artifact is not None:
            if artifact.size_bytes is not None and artifact.size_bytes != size:
                raise StructureProcessingError(
                    "Structure object size differs from artifact metadata"
                )
            if artifact.checksum and artifact.checksum != checksum:
                raise StructureProcessingError(
                    "Structure object SHA-256 differs from artifact metadata"
                )
        chains = parse_mmcif(local_path)
        validations = [validate_chain_sequence(chain, protein.sequence or "") for chain in chains]
        accepted = [
            validation
            for validation in validations
            if validation.outcome in {"exact_match", "partial_match"}
        ]
        if len(accepted) > 1:
            validation_by_chain = {
                item.chain_id: (
                    ChainValidation(
                        chain_id=item.chain_id,
                        outcome="ambiguous",
                        sequence_identity=item.sequence_identity,
                        canonical_coverage=item.canonical_coverage,
                        aligned_residues=item.aligned_residues,
                        canonical_start=item.canonical_start,
                        canonical_end=item.canonical_end,
                        reason="Multiple chains independently match the same canonical protein",
                    )
                    if item.outcome in {"exact_match", "partial_match"}
                    else item
                )
                for item in validations
            }
        else:
            validation_by_chain = {item.chain_id: item for item in validations}

        chain_by_id: dict[str, ParsedChain] = {chain.chain_id: chain for chain in chains}
        verified = ambiguous = mismatching = 0
        outcomes: dict[str, dict[str, Any]] = {}
        for chain_id, validation in validation_by_chain.items():
            row = session.scalar(
                select(StructureProteinChain).where(
                    StructureProteinChain.structure_id == structure.structure_id,
                    StructureProteinChain.chain_id == chain_id,
                )
            )
            if validation.outcome in {"exact_match", "partial_match"}:
                if row is None:
                    row = StructureProteinChain(
                        structure_id=structure.structure_id,
                        protein_id=protein.protein_id,
                        chain_id=chain_id,
                    )
                    session.add(row)
                elif row.protein_id != protein.protein_id:
                    # Existing rows without PP-21 provenance are provisional metadata backfills.
                    previous = structure.metadata_json.get("pp21_chain_validation", {}).get(
                        chain_id, {}
                    )
                    if previous.get("outcome") in {"exact_match", "partial_match"}:
                        raise StructureProcessingError(
                            f"Verified chain {chain_id} is already assigned to another protein"
                        )
                    row.protein_id = protein.protein_id
                chain = chain_by_id[chain_id]
                row.residue_start = chain.residue_start
                row.residue_end = chain.residue_end
                verified += 1
            elif validation.outcome == "ambiguous":
                ambiguous += 1
                if row is not None and row.protein_id == protein.protein_id:
                    session.delete(row)
            else:
                mismatching += 1
                if row is not None and row.protein_id == protein.protein_id:
                    session.delete(row)
            outcomes[chain_id] = {
                "outcome": validation.outcome,
                "sequence_identity": validation.sequence_identity,
                "canonical_coverage": validation.canonical_coverage,
                "aligned_residues": validation.aligned_residues,
                "canonical_start": validation.canonical_start,
                "canonical_end": validation.canonical_end,
                "reason": validation.reason,
            }

        structure.metadata_json = {
            **structure.metadata_json,
            "pp21_chain_validation": outcomes,
            "pp21_parser": {
                "name": "protein3d-mmcif",
                "version": PARSER_VERSION,
                "alignment_policy": "semi-global-needleman-wunsch-linear-gap-v1",
                "canonical_protein_id": str(protein.protein_id),
                "canonical_accession": protein.canonical_accession,
                "coordinate_sha256": checksum,
                "coordinate_size_bytes": size,
            },
        }
        records = [
            normalized_chain_record(chain, validation_by_chain[chain.chain_id]) for chain in chains
        ]
        output_path = output_dir / f"{structure.structure_id}.jsonl"
        write_jsonl(output_path, records)
        session.flush()
        return StructureResult(
            structure_id=str(structure.structure_id),
            source_structure_id=structure.source_structure_id,
            status="validated" if verified else ("ambiguous" if ambiguous else "mismatch"),
            parsed_chains=len(chains),
            verified_associations=verified,
            ambiguous_chains=ambiguous,
            mismatching_chains=mismatching,
            output_path=str(output_path),
        )


def process_structures(
    session: Session,
    *,
    object_store: MinioObjectStore,
    bucket: str,
    output_dir: Path,
    manifest_path: Path,
    limit: int,
) -> list[StructureResult]:
    """Process only successful PP-13 records from the supplied JSONL manifest."""
    if limit < 1 or limit > 10_000:
        raise ValueError("limit must be between 1 and 10000")
    manifest_records_by_key: dict[tuple[str, str], dict[str, Any]] = {}
    try:
        with manifest_path.open(encoding="utf-8") as manifest:
            for line_number, line in enumerate(manifest, start=1):
                if not line.strip():
                    continue
                try:
                    record = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise StructureProcessingError(
                        f"Invalid manifest JSON at line {line_number}: {exc}"
                    ) from exc
                if (
                    record.get("source") == "alphafold_db"
                    and record.get("status") == "downloaded"
                    and isinstance(record.get("artifact"), dict)
                ):
                    key = (
                        str(record.get("model_entity_id") or ""),
                        str(record.get("source_version") or "unversioned"),
                    )
                    if key[0]:
                        manifest_records_by_key[key] = record
    except OSError as exc:
        raise StructureProcessingError(f"Unable to read PP-13 manifest: {exc}") from exc

    results: list[StructureResult] = []
    manifest_records = list(manifest_records_by_key.values())
    for record in manifest_records[:limit]:
        source_version = record.get("source_version") or "unversioned"
        structure = session.scalar(
            select(Structure).where(
                Structure.source == "alphafold_db",
                Structure.source_structure_id == record.get("model_entity_id"),
                Structure.source_version == source_version,
            )
        )
        if structure is None:
            raise StructureProcessingError(
                f"Manifest structure {record.get('model_entity_id')} has no PP-12 metadata row"
            )
        if structure.metadata_json.get("protein_id") != record.get("protein_id"):
            raise StructureProcessingError(
                f"Manifest protein UUID conflicts with structure {structure.structure_id}"
            )
        try:
            result = process_structure(
                session,
                structure,
                object_store=object_store,
                bucket=bucket,
                output_dir=output_dir,
                manifest_artifact=record["artifact"],
            )
            session.commit()
            results.append(result)
        except Exception as exc:
            session.rollback()
            results.append(
                StructureResult(
                    structure_id=str(structure.structure_id),
                    source_structure_id=structure.source_structure_id,
                    status="failed",
                    parsed_chains=0,
                    verified_associations=0,
                    ambiguous_chains=0,
                    mismatching_chains=0,
                    output_path=None,
                    reason=f"{type(exc).__name__}: {exc}",
                )
            )
    return results
