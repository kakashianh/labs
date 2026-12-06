"""Unit tests for strict PP-17 manifest selection, parsing, and URI validation."""

import pytest

from protein3d.ingestion.spark_staging import (
    _crosswalk_row,
    _object_key_from_uri,
    _rejected_row,
    _select_artifacts,
    _validation_error,
)

pytestmark = pytest.mark.unit


def _record(name: str, status: str) -> dict[str, object]:
    return {
        "source": "string",
        "source_version": "12.5",
        "schema_version": "1.0",
        "status": status,
        "object_uri": f"s3://protein3d-artifacts/artifacts/validated/{name}.jsonl",
        "checksum": "a" * 64,
        "checksum_algorithm": "sha256",
        "size_bytes": 12,
        "metadata": {"artifact_name": name},
    }


def test_selects_only_supported_published_artifacts() -> None:
    records = [
        _record("crosswalk", "validated"),
        _record("rejected-interactions", "rejected"),
        _record("quality-report", "validated"),
        _record("raw-links", "raw"),
    ]
    selected = _select_artifacts(records, expected_bucket="protein3d-artifacts")
    assert set(selected) == {"crosswalk", "rejected-interactions", "quality-report"}
    assert selected["rejected-interactions"].status == "rejected"
    assert selected["crosswalk"].object_key == "artifacts/validated/crosswalk.jsonl"


def test_requires_crosswalk_and_quality_report() -> None:
    with pytest.raises(ValueError, match="required artifact: crosswalk"):
        _select_artifacts(
            [_record("quality-report", "validated")],
            expected_bucket="protein3d-artifacts",
        )


def test_rejects_wrong_status_for_known_artifact() -> None:
    with pytest.raises(ValueError, match="must have manifest status"):
        _select_artifacts(
            [
                _record("crosswalk", "raw"),
                _record("quality-report", "validated"),
            ],
            expected_bucket="protein3d-artifacts",
        )


@pytest.mark.parametrize(
    "uri",
    [
        "https://protein3d-artifacts/object",
        "s3://another-bucket/object",
        "s3://protein3d-artifacts/",
        "s3://protein3d-artifacts/artifacts/../secret",
    ],
)
def test_rejects_invalid_or_unsafe_s3_uri(uri: str) -> None:
    with pytest.raises(ValueError):
        _object_key_from_uri(uri, "protein3d-artifacts")


def test_crosswalk_parser_accepts_valid_record() -> None:
    line = (
        '{"mapping_status":"resolved","protein_id":"p1","reason_code":"EXACT_ALIAS",'
        '"taxon_id":9606,"uniprot_accession":"P12345","alias_sources":{},'
        '"string_ids":["9606.ENSP1"]}'
    )
    assert _crosswalk_row(line)[-1] == "P12345"


def test_crosswalk_parser_accepts_null_reason_code_for_mapped_record() -> None:
    line = (
        '{"mapping_status":"mapped","protein_id":"p1","reason_code":null,'
        '"taxon_id":9606,"uniprot_accession":"P12345","alias_sources":{},'
        '"string_ids":["9606.ENSP1"]}'
    )
    row = _crosswalk_row(line)
    assert row[3] is None
    assert row[-1] == "P12345"


def test_crosswalk_parser_rejects_non_string_reason_code() -> None:
    line = (
        '{"mapping_status":"mapped","protein_id":"p1","reason_code":7,'
        '"taxon_id":9606,"uniprot_accession":"P12345"}'
    )
    assert _validation_error(line, _crosswalk_row) == "INVALID_FIELD_TYPE"


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("{not-json}", "MALFORMED_JSON"),
        ("[]", "INVALID_RECORD_TYPE"),
        ('{"mapping_status":"resolved"}', "MISSING_REQUIRED_FIELD"),
        (
            '{"mapping_status":7,"protein_id":"p1","reason_code":"x",'
            '"taxon_id":9606,"uniprot_accession":"P12345"}',
            "INVALID_FIELD_TYPE",
        ),
    ],
)
def test_crosswalk_parser_classifies_invalid_rows(line: str, expected: str) -> None:
    assert _validation_error(line, _crosswalk_row) == expected


def test_rejected_parser_accepts_valid_record() -> None:
    line = (
        '{"combined_score":700,"reason_code":"OUT_OF_COHORT",'
        '"string_id_a":"a","string_id_b":"b","string_release":"12.5"}'
    )
    assert _rejected_row(line) == (700, "OUT_OF_COHORT", "a", "b", "12.5")


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("{broken", "MALFORMED_JSON"),
        ('{"combined_score":true}', "INVALID_FIELD_TYPE"),
        (
            '{"combined_score":"700","reason_code":"x","string_id_a":"a",'
            '"string_id_b":"b","string_release":"12.5"}',
            "INVALID_FIELD_TYPE",
        ),
    ],
)
def test_rejected_parser_classifies_invalid_rows(line: str, expected: str) -> None:
    assert _validation_error(line, _rejected_row) == expected
