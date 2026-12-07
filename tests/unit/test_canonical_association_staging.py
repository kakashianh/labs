"""Unit tests for the PP-18 primary UniProt snapshot contract."""

import hashlib
import json
from pathlib import Path

import pytest

from protein3d.ingestion.canonical_association_staging import (
    EXPECTED_QUERY_CONTRACT,
    EXPECTED_SNAPSHOT_SCHEMA,
    _load_verified_snapshot,
)

pytestmark = pytest.mark.unit


def _write_snapshot(tmp_path: Path, rows: list[dict[str, object]]) -> tuple[Path, Path]:
    snapshot = tmp_path / "mapping.jsonl"
    payload = "".join(
        json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n"
        for row in rows
    ).encode()
    snapshot.write_bytes(payload)
    manifest_path = tmp_path / "mapping.manifest.json"
    manifest_path.write_text(
        json.dumps(
            {
                "schema_version": EXPECTED_SNAPSHOT_SCHEMA,
                "query_contract": EXPECTED_QUERY_CONTRACT,
                "source": "uniprot",
                "source_version": "2026_04",
                "snapshot_sha256": hashlib.sha256(payload).hexdigest(),
                "snapshot_size_bytes": len(payload),
                "row_count": len(rows),
            }
        ),
        encoding="utf-8",
    )
    return snapshot, manifest_path


def _row(**overrides: object) -> dict[str, object]:
    row: dict[str, object] = {
        "source": "uniprot",
        "source_version": "2026_04",
        "source_id": "P12345",
        "mapping_status": "resolved",
        "protein_id": "6a8c5cfc-00e9-434c-8b49-acf68a51734f",
        "protein_canonical_accession": "P12345",
        "organism_id": "9606",
        "mapping_evidence": "authoritative primary mapping",
    }
    row.update(overrides)
    return row


def test_loads_checksum_verified_primary_snapshot(tmp_path: Path) -> None:
    snapshot, manifest = _write_snapshot(tmp_path, [_row()])

    rows, metadata = _load_verified_snapshot(snapshot, manifest)

    assert len(rows) == 1
    assert rows[0]["source_id"] == "P12345"
    assert metadata["source_version"] == "2026_04"


def test_rejects_snapshot_checksum_mismatch(tmp_path: Path) -> None:
    snapshot, manifest = _write_snapshot(tmp_path, [_row()])
    snapshot.write_text(snapshot.read_text(encoding="utf-8") + "\n", encoding="utf-8")

    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        _load_verified_snapshot(snapshot, manifest)


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"source_id": ""}, "invalid identity row"),
        ({"source": "uniprot_secondary"}, "invalid identity row"),
        ({"source_version": "2025_01"}, "invalid identity row"),
    ],
)
def test_rejects_invalid_primary_identity_rows(
    tmp_path: Path, overrides: dict[str, object], message: str
) -> None:
    snapshot, manifest = _write_snapshot(tmp_path, [_row(**overrides)])

    with pytest.raises(ValueError, match=message):
        _load_verified_snapshot(snapshot, manifest)


def test_rejects_wrong_snapshot_query_contract(tmp_path: Path) -> None:
    snapshot, manifest = _write_snapshot(tmp_path, [_row()])
    metadata = json.loads(manifest.read_text(encoding="utf-8"))
    metadata["query_contract"] = "secondary_mapping_or_fuzzy_match"
    manifest.write_text(json.dumps(metadata), encoding="utf-8")

    with pytest.raises(ValueError, match="query contract"):
        _load_verified_snapshot(snapshot, manifest)



def test_preserves_unresolved_snapshot_rows_for_reconciliation(tmp_path: Path) -> None:
    snapshot, manifest = _write_snapshot(
        tmp_path,
        [
            _row(
                mapping_status="unresolved",
                protein_id=None,
                protein_canonical_accession=None,
                organism_id=None,
            )
        ],
    )

    rows, _metadata = _load_verified_snapshot(snapshot, manifest)

    assert len(rows) == 1
    assert rows[0]["mapping_status"] == "unresolved"
    assert rows[0]["protein_id"] is None



def test_rejects_invalid_uuid_for_resolved_mapping(tmp_path: Path) -> None:
    snapshot, manifest = _write_snapshot(
        tmp_path,
        [_row(protein_id="not-a-uuid")],
    )

    with pytest.raises(ValueError, match="invalid canonical UUID"):
        _load_verified_snapshot(snapshot, manifest)
