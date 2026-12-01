from __future__ import annotations

import json

import pytest

from protein3d.ingestion.publication import (
    _canonical_jsonl,
    _safe_segment,
    build_ingestion_idempotency_key,
)


def test_ingestion_idempotency_key_is_stable_across_mapping_order() -> None:
    first = build_ingestion_idempotency_key(
        source="string",
        source_version="12.0",
        dataset_name="human-ppi",
        parameters={"taxon": 9606, "threshold": 700},
    )
    second = build_ingestion_idempotency_key(
        source="string",
        source_version="12.0",
        dataset_name="human-ppi",
        parameters={"threshold": 700, "taxon": 9606},
    )
    assert first == second
    assert len(first) == 64


def test_ingestion_idempotency_key_changes_with_source_release() -> None:
    baseline = build_ingestion_idempotency_key(
        source="string",
        source_version="12.0",
        dataset_name="human-ppi",
        parameters={"taxon": 9606},
    )
    changed = build_ingestion_idempotency_key(
        source="string",
        source_version="12.1",
        dataset_name="human-ppi",
        parameters={"taxon": 9606},
    )
    assert baseline != changed


def test_canonical_jsonl_is_deterministic_and_newline_terminated() -> None:
    payload = _canonical_jsonl([{"b": 2, "a": 1}, {"id": "P12345"}])
    assert payload == b'{"a":1,"b":2}\\n{"id":"P12345"}\\n'
    assert json.loads(payload.splitlines()[0]) == {"a": 1, "b": 2}


def test_canonical_jsonl_rejects_non_finite_numbers() -> None:
    with pytest.raises(ValueError):
        _canonical_jsonl([{"score": float("nan")}])


@pytest.mark.parametrize("value", ["", " ", ".", "..", "../escape", "folder/name"])
def test_safe_segment_rejects_empty_or_path_traversal(value: str) -> None:
    with pytest.raises(ValueError):
        _safe_segment(value)
