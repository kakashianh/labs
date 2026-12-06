"""Unit tests for strict PP-17 manifest selection and URI validation."""

import pytest

from protein3d.ingestion.spark_staging import (
    _object_key_from_uri,
    _select_artifacts,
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
