"""Unit tests for PP-16 biological source-contract validators."""

import pytest

from protein3d.ingestion.validators import (
    validate_go_annotation,
    validate_id_mapping,
    validate_ppi_edge,
    validate_structure_metadata,
)


@pytest.mark.unit
def test_structure_metadata_requires_storage_uri_and_supported_format() -> None:
    valid = {
        "structure_id": "structure-1",
        "source": "alphafold_db",
        "source_structure_id": "AF-P12345-F1",
        "format": "mmcif",
        "artifact_uri": "s3://protein3d-artifacts/artifacts/raw/model.cif",
        "schema_version": "1.0",
    }
    assert validate_structure_metadata(valid).accepted
    invalid = {**valid, "format": "xyz", "artifact_uri": "file:///tmp/model.cif"}
    result = validate_structure_metadata(invalid)
    assert not result.accepted
    assert set(result.reason_codes) == {"VALUE_NOT_ALLOWED", "INVALID_ARTIFACT_URI"}


@pytest.mark.unit
def test_ppi_edge_preserves_source_score_and_rejects_self_interaction() -> None:
    valid = {
        "source_protein_id": "protein-1",
        "target_protein_id": "protein-2",
        "confidence": {
            "value": 850,
            "scale": "0..1000",
            "meaning": "source interaction confidence",
        },
        "evidence": [{"type": "database", "reference": "record-1"}],
        "source": "string",
        "source_version": "12.5",
        "directionality": "undirected",
        "schema_version": "1.0",
    }
    assert validate_ppi_edge(valid).accepted
    invalid = {
        **valid,
        "target_protein_id": "protein-1",
        "confidence": {"value": 1200, "scale": "0..1000"},
    }
    result = validate_ppi_edge(invalid)
    assert not result.accepted
    assert set(result.reason_codes) == {"SELF_INTERACTION", "CONFIDENCE_OUT_OF_RANGE"}


@pytest.mark.unit
def test_ppi_edge_quarantines_unknown_confidence_scale_without_rewriting_score() -> None:
    record = {
        "source_protein_id": "protein-1",
        "target_protein_id": "protein-2",
        "confidence": {"value": 850, "scale": "source-native"},
        "evidence": [{"type": "experiment"}],
        "source": "example",
        "source_version": "v1",
        "directionality": "undirected",
        "schema_version": "1.0",
    }
    result = validate_ppi_edge(record)
    assert result.accepted
    assert result.reason_codes == ("UNKNOWN_CONFIDENCE_SCALE",)


@pytest.mark.unit
def test_id_mapping_enforces_resolved_and_unresolved_identity_rules() -> None:
    resolved = {
        "source": "uniprot",
        "source_id": "P12345",
        "mapping_status": "resolved",
        "source_version": "2026_06",
        "protein_id": "internal-uuid",
        "uniprot_accession": "P12345",
    }
    assert validate_id_mapping(resolved).accepted
    unresolved = {
        "source": "string",
        "source_id": "9606.ENSP000001",
        "mapping_status": "unresolved",
        "source_version": "12.5",
        "protein_id": "internal-uuid",
    }
    result = validate_id_mapping(unresolved)
    assert not result.accepted
    assert result.reason_codes == ("UNSAFE_INTERNAL_PROTEIN_ID",)


@pytest.mark.unit
def test_go_annotation_validates_go_identifier_and_preserves_qualifier() -> None:
    valid = {
        "protein_id": "internal-uuid",
        "go_id": "GO:0008150",
        "evidence_code": "IDA",
        "qualifier": "NOT",
        "reference": "PMID:123456",
        "assigned_by": "UniProt",
        "source_version": "2026_06",
        "schema_version": "1.0",
    }
    assert validate_go_annotation(valid).accepted
    invalid = {**valid, "go_id": "GO:8150"}
    result = validate_go_annotation(invalid)
    assert not result.accepted
    assert result.reason_codes == ("INVALID_GO_ID",)
