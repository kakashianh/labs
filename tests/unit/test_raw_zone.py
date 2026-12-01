"""Unit tests for immutable raw-zone paths and atomic file integrity."""

import hashlib
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from protein3d.ingestion.raw_zone import (
    atomic_write_chunks,
    build_raw_object_key,
    verify_file_integrity,
)


@pytest.mark.unit
def test_raw_key_is_partitioned_and_content_addressed() -> None:
    checksum = hashlib.sha256(b"sample").hexdigest()
    key = build_raw_object_key(
        source="STRING PPI",
        source_version="12.5",
        retrieved_on=date(2026, 12, 1),
        logical_name="human-interactions",
        checksum=checksum,
        extension=".tsv",
    )
    assert key == (
        f"raw/STRING_PPI/version=12.5/date=2026-12-01/human-interactions-{checksum[:16]}.tsv"
    )


@pytest.mark.unit
@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"source": "../escape"}, "path separators"),
        ({"source_version": ".."}, "path separators"),
        ({"checksum": "not-a-digest"}, "SHA-256"),
        ({"extension": "tar.gz"}, "extension"),
    ],
)
def test_raw_key_rejects_unsafe_components(kwargs: dict[str, Any], message: str) -> None:
    values: dict[str, Any] = {
        "source": "string",
        "source_version": "12.5",
        "retrieved_on": date(2026, 12, 1),
        "logical_name": "interactions",
        "checksum": hashlib.sha256(b"sample").hexdigest(),
        "extension": "tsv",
    }
    values.update(kwargs)
    with pytest.raises(ValueError, match=message):
        build_raw_object_key(**values)


@pytest.mark.unit
def test_atomic_write_streams_hash_and_replaces_destination(tmp_path: Path) -> None:
    destination = tmp_path / "raw" / "sample.tsv"
    destination.parent.mkdir()
    destination.write_bytes(b"old snapshot")
    result = atomic_write_chunks(destination, [b"new ", b"snapshot"])
    assert destination.read_bytes() == b"new snapshot"
    assert result.size_bytes == len(b"new snapshot")
    assert result.checksum == hashlib.sha256(b"new snapshot").hexdigest()
    assert (
        verify_file_integrity(
            destination,
            expected_size=result.size_bytes,
            expected_checksum=result.checksum,
        )
        == result
    )
    assert list(destination.parent.glob("*.part")) == []


@pytest.mark.unit
def test_atomic_write_does_not_replace_destination_on_failure(tmp_path: Path) -> None:
    destination = tmp_path / "sample.tsv"
    destination.write_bytes(b"known-good")
    with pytest.raises(ValueError, match="size limit"):
        atomic_write_chunks(destination, [b"too", b"large"], max_bytes=4)
    assert destination.read_bytes() == b"known-good"
    assert list(tmp_path.glob("*.part")) == []


@pytest.mark.unit
def test_atomic_write_rejects_empty_content(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="cannot be empty"):
        atomic_write_chunks(tmp_path / "empty", [])


@pytest.mark.unit
def test_verify_integrity_detects_corruption(tmp_path: Path) -> None:
    path = tmp_path / "artifact"
    path.write_bytes(b"changed")
    with pytest.raises(ValueError, match="checksum mismatch"):
        verify_file_integrity(path, expected_checksum=hashlib.sha256(b"original").hexdigest())
