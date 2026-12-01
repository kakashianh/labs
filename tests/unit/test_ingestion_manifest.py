"""Unit tests for the shared PP-16 JSONL manifest contract."""

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from protein3d.ingestion.manifest import (
    IngestionManifestRecord,
    JsonlManifestWriter,
    ManifestStatus,
    parse_jsonl_manifest,
    write_jsonl_record,
)


@pytest.mark.unit
def test_manifest_record_serializes_versioned_envelope(tmp_path: Path) -> None:
    record = IngestionManifestRecord(
        source="string",
        source_version="12.5",
        status=ManifestStatus.RAW,
        retrieved_at=datetime.now(UTC).isoformat(),
        object_key="raw/string/version=12.5/date=2026-12-01/ppi.tsv-aabbccdd.tsv",
        object_uri=(
            "s3://protein3d-artifacts/artifacts/raw/string/version=12.5/"
            "date=2026-12-01/ppi.tsv-aabbccdd.tsv"
        ),
        checksum="a" * 64,
        checksum_algorithm="sha256",
        size_bytes=123,
        content_type="text/tab-separated-values",
        source_parameters={"taxon_id": 9606, "required_score": 700},
        record_key="9606.ENSP000001:9606.ENSP000002",
    )
    path = tmp_path / "manifests" / "string.jsonl"
    with JsonlManifestWriter(path) as writer:
        writer.write(record)
    parsed = parse_jsonl_manifest(path)
    assert len(parsed) == 1
    assert parsed[0]["schema_version"] == "1.0"
    assert parsed[0]["status"] == "raw"
    assert parsed[0]["source_parameters"]["taxon_id"] == 9606
    assert parsed[0]["reason_codes"] == []


@pytest.mark.unit
def test_manifest_rejected_and_quarantined_records_require_reason_codes() -> None:
    for status in (ManifestStatus.REJECTED, ManifestStatus.QUARANTINED):
        with pytest.raises(ValueError, match="reason_codes"):
            IngestionManifestRecord(
                source="string",
                source_version="12.5",
                status=status,
                retrieved_at=datetime.now(UTC).isoformat(),
            )


@pytest.mark.unit
@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"size_bytes": -1}, "size_bytes"),
        ({"checksum": "a" * 64}, "provided together"),
        ({"checksum": "z" * 64, "checksum_algorithm": "sha256"}, "hexadecimal"),
        ({"checksum": "a" * 63, "checksum_algorithm": "sha256"}, "64 hexadecimal"),
        ({"object_uri": "file:///tmp/a"}, "s3://"),
        ({"retrieved_at": "not-a-date"}, "ISO-8601"),
    ],
)
def test_manifest_rejects_invalid_integrity_metadata(
    kwargs: dict[str, Any], message: str
) -> None:
    values: dict[str, Any] = {
        "source": "string",
        "source_version": "12.5",
        "status": ManifestStatus.RAW,
        "retrieved_at": datetime.now(UTC).isoformat(),
    }
    values.update(kwargs)
    with pytest.raises(ValueError, match=message):
        IngestionManifestRecord(**values)


@pytest.mark.unit
def test_jsonl_writer_preserves_legacy_mapping_shape(tmp_path: Path) -> None:
    path = tmp_path / "legacy.jsonl"
    with JsonlManifestWriter(path) as writer:
        writer.write({"source": "alphafold_db", "status": "downloaded", "protein_id": "uuid"})
    line = path.read_text(encoding="utf-8")
    assert line.endswith("\n")
    assert json.loads(line) == {
        "protein_id": "uuid",
        "source": "alphafold_db",
        "status": "downloaded",
    }


@pytest.mark.unit
def test_jsonl_writer_rejects_non_json_values(tmp_path: Path) -> None:
    path = tmp_path / "invalid.jsonl"
    with JsonlManifestWriter(path) as writer:
        with pytest.raises(ValueError, match="not JSON serializable"):
            writer.write({"value": object()})
    assert path.read_text(encoding="utf-8") == ""


@pytest.mark.unit
def test_write_jsonl_record_requires_open_stream() -> None:
    from io import StringIO

    stream = StringIO()
    write_jsonl_record(stream, {"z": 1, "a": 2})
    assert stream.getvalue() == '{"a":2,"z":1}\n'

@pytest.mark.unit
def test_manifest_rejects_uri_that_points_to_a_different_object() -> None:
    with pytest.raises(ValueError, match="exact manifest object_key"):
        IngestionManifestRecord(
            source="string",
            source_version="12.5",
            status=ManifestStatus.RAW,
            retrieved_at=datetime.now(UTC).isoformat(),
            object_key="raw/string/expected.tsv",
            object_uri="s3://protein3d-artifacts/artifacts/raw/string/other.tsv",
        )


@pytest.mark.unit
def test_rejected_manifest_records_remain_inspectable(tmp_path: Path) -> None:
    path = tmp_path / "rejected.jsonl"
    record = IngestionManifestRecord(
        source="string",
        source_version="12.5",
        status=ManifestStatus.REJECTED,
        retrieved_at=datetime.now(UTC).isoformat(),
        record_key="9606.ENSP000001:9606.ENSP000001",
        reason_codes=("SELF_INTERACTION",),
        metadata={"source_row": 17},
    )
    with JsonlManifestWriter(path) as writer:
        writer.write(record)
    parsed = parse_jsonl_manifest(path)
    assert parsed[0]["status"] == "rejected"
    assert parsed[0]["reason_codes"] == ["SELF_INTERACTION"]
    assert parsed[0]["metadata"]["source_row"] == 17


@pytest.mark.unit
def test_manifest_parser_reports_invalid_line_number(tmp_path: Path) -> None:
    path = tmp_path / "broken.jsonl"
    path.write_text('{"ok":true}\nnot-json\n', encoding="utf-8")
    with pytest.raises(ValueError, match="line 2"):
        parse_jsonl_manifest(path)
