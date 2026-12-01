"""Immutable raw-zone naming and atomic local artifact writes."""

from __future__ import annotations

import hashlib
import os
import re
import tempfile
from dataclasses import dataclass
from collections.abc import Iterable
from datetime import date
from pathlib import Path, PurePosixPath


@dataclass(frozen=True, slots=True)
class FileIntegrity:
    """Integrity metadata calculated while writing an artifact."""

    size_bytes: int
    checksum: str
    checksum_algorithm: str = "sha256"


def _safe_segment(value: str, field: str) -> str:
    if "/" in value or "\\" in value or value.strip() in {".", ".."}:
        raise ValueError(f"{field} must not contain path separators or traversal segments")
    normalized = re.sub(r"[^A-Za-z0-9_.-]+", "_", value.strip())
    if not normalized or normalized in {".", ".."}:
        raise ValueError(f"{field} must contain a safe non-empty path segment")
    return normalized


def build_raw_object_key(
    *,
    source: str,
    source_version: str,
    retrieved_on: date,
    logical_name: str,
    checksum: str,
    extension: str,
) -> str:
    """Build a content-addressed raw key partitioned by source/release/date."""
    if len(checksum) != 64:
        raise ValueError("checksum must be a SHA-256 hex digest")
    try:
        int(checksum, 16)
    except ValueError as exc:
        raise ValueError("checksum must be a SHA-256 hex digest") from exc
    suffix = extension.lstrip(".")
    if not re.fullmatch(r"[A-Za-z0-9]{1,12}", suffix):
        raise ValueError("extension must be a short alphanumeric suffix")
    parts = (
        "raw",
        _safe_segment(source, "source"),
        f"version={_safe_segment(source_version, 'source_version')}",
        f"date={retrieved_on.isoformat()}",
        f"{_safe_segment(logical_name, 'logical_name')}-{checksum[:16]}.{suffix.lower()}",
    )
    return PurePosixPath(*parts).as_posix()


def atomic_write_chunks(
    destination: Path,
    chunks: Iterable[bytes],
    *,
    max_bytes: int | None = None,
) -> FileIntegrity:
    """Write chunks to a sibling temporary file, then atomically replace target."""
    if max_bytes is not None and max_bytes < 1:
        raise ValueError("max_bytes must be positive")
    destination.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{destination.name}.", suffix=".part", dir=destination.parent
    )
    temporary = Path(temporary_name)
    digest = hashlib.sha256()
    size = 0
    try:
        with os.fdopen(descriptor, "wb") as output:
            for chunk in chunks:
                if not isinstance(chunk, bytes):
                    raise TypeError("Artifact chunks must be bytes")
                size += len(chunk)
                if max_bytes is not None and size > max_bytes:
                    raise ValueError(f"Artifact exceeds configured size limit ({max_bytes} bytes)")
                digest.update(chunk)
                output.write(chunk)
            output.flush()
            os.fsync(output.fileno())
        if size == 0:
            raise ValueError("Artifact content cannot be empty")
        os.replace(temporary, destination)
        return FileIntegrity(size_bytes=size, checksum=digest.hexdigest())
    except Exception:
        temporary.unlink(missing_ok=True)
        raise


def verify_file_integrity(
    path: Path, *, expected_size: int | None = None, expected_checksum: str | None = None
) -> FileIntegrity:
    """Recalculate a local file's size and SHA-256 and compare expectations."""
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as source:
        while chunk := source.read(1024 * 1024):
            size += len(chunk)
            digest.update(chunk)
    checksum = digest.hexdigest()
    if expected_size is not None and size != expected_size:
        raise ValueError(f"Artifact size mismatch: expected {expected_size}, got {size}")
    if expected_checksum is not None and checksum != expected_checksum:
        raise ValueError("Artifact SHA-256 checksum mismatch")
    return FileIntegrity(size_bytes=size, checksum=checksum)
