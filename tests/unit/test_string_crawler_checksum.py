from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from protein3d.ingestion.string_crawler import _verify_aliases_checksum


def test_aliases_checksum_accepts_exact_pinned_bytes(tmp_path: Path) -> None:
    artifact = tmp_path / "9606.protein.aliases.txt.gz"
    payload = b"pinned aliases artifact"
    artifact.write_bytes(payload)

    assert _verify_aliases_checksum(artifact, hashlib.sha256(payload).hexdigest()) == (
        hashlib.sha256(payload).hexdigest()
    )


def test_aliases_checksum_rejects_mismatch(tmp_path: Path) -> None:
    artifact = tmp_path / "9606.protein.aliases.txt.gz"
    artifact.write_bytes(b"changed aliases artifact")

    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        _verify_aliases_checksum(artifact, "a" * 64)


def test_aliases_checksum_rejects_missing_artifact(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="does not exist"):
        _verify_aliases_checksum(tmp_path / "missing.txt.gz", "a" * 64)


@pytest.mark.parametrize("invalid", ["", "A" * 64, "f" * 63, "g" * 64])
def test_aliases_checksum_rejects_invalid_pin(tmp_path: Path, invalid: str) -> None:
    artifact = tmp_path / "aliases.gz"
    artifact.write_bytes(b"irrelevant")
    with pytest.raises(ValueError, match="64 lowercase hexadecimal"):
        _verify_aliases_checksum(artifact, invalid)
