"""Versioned JSONL manifest contracts shared by ingestion adapters.

The writer also supports legacy mapping records so existing source manifests can
adopt the common serialization guarantees without breaking downstream readers.
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import IO, Any
from urllib.parse import urlsplit


class ManifestStatus(StrEnum):
    """Lifecycle classification for a source record or artifact."""

    RAW = "raw"
    VALIDATED = "validated"
    REJECTED = "rejected"
    QUARANTINED = "quarantined"


@dataclass(frozen=True, slots=True)
class IngestionManifestRecord:
    """Portable manifest envelope for an immutable source artifact."""

    source: str
    source_version: str
    status: ManifestStatus
    retrieved_at: str
    object_key: str | None = None
    object_uri: str | None = None
    checksum: str | None = None
    checksum_algorithm: str | None = None
    size_bytes: int | None = None
    content_type: str | None = None
    source_parameters: Mapping[str, Any] = field(default_factory=dict)
    record_key: str | None = None
    reason_codes: tuple[str, ...] = ()
    metadata: Mapping[str, Any] = field(default_factory=dict)
    schema_version: str = "1.0"

    def __post_init__(self) -> None:
        if not self.source.strip():
            raise ValueError("Manifest source must be non-empty")
        if not self.source_version.strip():
            raise ValueError("Manifest source_version must be non-empty")
        if not self.schema_version.strip():
            raise ValueError("Manifest schema_version must be non-empty")
        try:
            timestamp = datetime.fromisoformat(self.retrieved_at.replace("Z", "+00:00"))
            if timestamp.tzinfo is None:
                raise ValueError("retrieved_at must include a timezone")
        except ValueError as exc:
            raise ValueError("retrieved_at must be an ISO-8601 timestamp") from exc
        if self.size_bytes is not None and self.size_bytes < 0:
            raise ValueError("Manifest size_bytes cannot be negative")
        if (self.checksum is None) != (self.checksum_algorithm is None):
            raise ValueError("checksum and checksum_algorithm must be provided together")
        if self.checksum_algorithm == "sha256":
            if self.checksum is None or len(self.checksum) != 64:
                raise ValueError("SHA-256 checksum must contain 64 hexadecimal characters")
            try:
                int(self.checksum, 16)
            except ValueError as exc:
                raise ValueError("SHA-256 checksum must be hexadecimal") from exc
        if self.object_uri is not None:
            parsed_uri = urlsplit(self.object_uri)
            if parsed_uri.scheme != "s3" or not parsed_uri.netloc:
                raise ValueError("object_uri must use the configured s3:// URI contract")
            if self.object_key is not None and not parsed_uri.path.lstrip("/").endswith(
                self.object_key
            ):
                raise ValueError("object_uri must reference the exact manifest object_key")
        if self.status in {ManifestStatus.REJECTED, ManifestStatus.QUARANTINED} and not (
            self.reason_codes
        ):
            raise ValueError("Rejected and quarantined records require reason_codes")

    def to_dict(self) -> dict[str, Any]:
        """Return JSON-compatible data with enum values and stable field names."""
        result = asdict(self)
        result["status"] = self.status.value
        result["reason_codes"] = list(self.reason_codes)
        return result


def write_jsonl_record(
    stream: IO[str], record: IngestionManifestRecord | Mapping[str, Any], *, fsync: bool = False
) -> None:
    """Append one canonical JSON object and flush it before returning."""
    payload = record.to_dict() if isinstance(record, IngestionManifestRecord) else dict(record)
    try:
        line = json.dumps(
            payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
        )
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Manifest record is not JSON serializable: {exc}") from exc
    stream.write(line + "\n")
    stream.flush()
    if fsync:
        descriptor = stream.fileno()
        os.fsync(descriptor)


class JsonlManifestWriter:
    """Append-only JSONL writer with deterministic serialization."""

    def __init__(self, path: Path, *, fsync: bool = False) -> None:
        self.path = path
        self.fsync = fsync
        self._stream: IO[str] | None = None

    def __enter__(self) -> JsonlManifestWriter:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._stream = self.path.open("a", encoding="utf-8")
        return self

    def write(self, record: IngestionManifestRecord | Mapping[str, Any]) -> None:
        if self._stream is None:
            raise RuntimeError("Manifest writer must be used as a context manager")
        write_jsonl_record(self._stream, record, fsync=self.fsync)

    def __exit__(self, *_: object) -> None:
        if self._stream is not None:
            self._stream.close()
            self._stream = None


def parse_jsonl_manifest(path: Path) -> list[dict[str, Any]]:
    """Read a JSONL manifest and report malformed line numbers precisely."""
    records: list[dict[str, Any]] = []
    with path.open(encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, start=1):
            if not line.strip():
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid manifest JSON at line {line_number}") from exc
            if not isinstance(record, dict):
                raise ValueError(f"Manifest line {line_number} must contain a JSON object")
            records.append(record)
    return records
