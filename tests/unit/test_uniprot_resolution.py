"""Unit tests for chunk selection and cross-chunk UniProt reconciliation."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from protein3d.ingestion.uniprot_resolution import (
    _chunk_accessions,
    _cross_chunk_candidate_owners,
)


@pytest.mark.unit
def test_chunk_selection_covers_sorted_sample_without_overlap() -> None:
    cohort = [
        "Q9Y6K9",
        "P06493",
        "A0A024QZ33",
        "A0A024QZ42",
        "A0A024QZP7",
        "A0A024QZW4",
        "A0A024QZX5",
        "A0A024R0K5",
        "A0A024R0Y4",
        "A0A024R214",
    ]
    chunks = [
        _chunk_accessions(cohort, sample_limit=10, chunk_size=2, chunk_index=index)
        for index in range(5)
    ]
    flattened = [accession for chunk in chunks for accession in chunk]
    assert len(flattened) == 10
    assert len(set(flattened)) == 10
    assert flattened == sorted(cohort)


@pytest.mark.unit
def test_chunk_selection_preserves_sample_limit_and_default_first_chunk() -> None:
    cohort = ["Q9Y6K9", "P06493", "A0A024QZ33"]
    assert _chunk_accessions(
        cohort, sample_limit=2, chunk_size=1, chunk_index=None
    ) == ["A0A024QZ33"]
    assert _chunk_accessions(
        cohort, sample_limit=None, chunk_size=None, chunk_index=None
    ) == sorted(cohort)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("chunk_size", "chunk_index", "message"),
    [
        (None, 0, "requires chunk_size"),
        (0, 0, "chunk_size must be positive"),
        (2, -1, "chunk_index must be non-negative"),
        (2, 0, "sample_limit must be positive"),
    ],
)
def test_chunk_selection_rejects_invalid_arguments(
    chunk_size: int | None, chunk_index: int | None, message: str
) -> None:
    sample_limit = 0 if message.startswith("sample_limit") else None
    with pytest.raises(ValueError, match=message):
        _chunk_accessions(
            ["P06493"],
            sample_limit=sample_limit,
            chunk_size=chunk_size,
            chunk_index=chunk_index,
        )


@pytest.mark.unit
def test_candidate_ownership_detects_cross_chunk_many_to_one() -> None:
    first = SimpleNamespace(
        source_id="A0A024QZ33",
        mapping_evidence=json.dumps({"candidates": ["P06493"]}),
    )
    second = SimpleNamespace(
        source_id="A0A024QZ42",
        mapping_evidence=json.dumps({"candidates": ["P06493"]}),
    )
    third = SimpleNamespace(
        source_id="A0A024QZP7",
        mapping_evidence=json.dumps({"candidates": ["Q9Y6K9"]}),
    )

    owners = _cross_chunk_candidate_owners([first, second, third])  # type: ignore[arg-type]

    assert owners["P06493"] == {"A0A024QZ33", "A0A024QZ42"}
    assert owners["Q9Y6K9"] == {"A0A024QZP7"}


@pytest.mark.unit
def test_candidate_ownership_ignores_malformed_evidence() -> None:
    row = SimpleNamespace(source_id="A0A024QZ33", mapping_evidence="{invalid")
    assert _cross_chunk_candidate_owners([row]) == {}  # type: ignore[arg-type]
