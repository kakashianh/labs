"""UniProt REST response parsing and pagination tests."""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import parse_qs, urlparse
from urllib.request import Request

import pytest

from protein3d.ingestion.uniprot import (
    UniProtClient,
    UniProtContractError,
    UniProtRejectedRecord,
    parse_uniprot_entry,
)


def valid_entry(**overrides: Any) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "primaryAccession": "P12345",
        "organism": {"taxonId": 9606},
        "proteinDescription": {
            "recommendedName": {"fullName": {"value": "Example protein"}}
        },
        "genes": [{"geneName": {"value": "EXAMPLE"}}, {"geneName": {"value": "EX2"}}],
        "sequence": {"length": 4, "value": "ACDE"},
    }
    entry.update(overrides)
    return entry


@pytest.mark.unit
def test_parse_uniprot_entry_extracts_canonical_metadata() -> None:
    protein = parse_uniprot_entry(valid_entry(), expected_taxonomy_id=9606)
    assert protein.accession == "P12345"
    assert protein.taxonomy_id == 9606
    assert protein.protein_name == "Example protein"
    assert protein.gene_names == ("EXAMPLE", "EX2")
    assert protein.sequence_length == 4
    assert protein.sequence == "ACDE"


@pytest.mark.unit
@pytest.mark.parametrize(
    ("entry", "reason"),
    [
        (valid_entry(primaryAccession="P12345-2"), "isoform_accession_not_imported"),
        (valid_entry(organism={"taxonId": 10090}), "out_of_taxonomy"),
        (valid_entry(organism={}), "missing_taxonomy_id"),
        (valid_entry(sequence={"length": 5, "value": "ACDE"}), "sequence_length_mismatch"),
        (valid_entry(sequence={"length": 3, "value": "AC*"}), "invalid_sequence"),
    ],
)
def test_parse_uniprot_entry_rejects_invalid_or_out_of_scope_records(
    entry: dict[str, Any], reason: str
) -> None:
    with pytest.raises(UniProtRejectedRecord) as error:
        parse_uniprot_entry(entry, expected_taxonomy_id=9606)
    assert error.value.reason == reason


@pytest.mark.unit
def test_initial_url_targets_configured_reference_proteome() -> None:
    client = UniProtClient(page_size=250)
    parsed = urlparse(client.initial_url("UP000005640"))
    query = parse_qs(parsed.query)
    assert parsed.scheme == "https"
    assert parsed.netloc == "rest.uniprot.org"
    assert query["query"] == ["proteome:UP000005640"]
    assert query["format"] == ["json"]
    assert query["size"] == ["250"]
    assert "sequence" in query["fields"][0].split(",")


@pytest.mark.unit
def test_pagination_uses_link_header_and_honors_sample_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    records = [valid_entry(), valid_entry(primaryAccession="Q9Y261")]
    raw = json.dumps({"results": records}).encode()

    class FakeResponse:
        headers = {
            "X-Total-Results": "2",
            "X-UniProt-Release": "2026_01",
            "X-UniProt-Release-Date": "2026-01-14",
            "Link": '<https://rest.uniprot.org/uniprotkb/search?cursor=next>; rel="next"',
        }

        def __enter__(self) -> FakeResponse:
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def read(self) -> bytes:
            return raw

    requested: list[str] = []

    def fake_urlopen(request: Request, timeout: float) -> FakeResponse:
        requested.append(request.full_url)
        return FakeResponse()

    monkeypatch.setattr("protein3d.ingestion.uniprot.urlopen", fake_urlopen)
    client = UniProtClient()
    pages = list(client.iter_pages("UP000005640", sample_limit=1))
    assert len(pages) == 1
    assert len(pages[0].records) == 1
    assert pages[0].release == "2026_01"
    assert pages[0].total_results == 2
    assert pages[0].next_url is not None
    assert len(requested) == 1


@pytest.mark.unit
def test_pagination_rejects_links_to_another_host() -> None:
    client = UniProtClient()
    with pytest.raises(UniProtContractError, match="escaped"):
        client._validate_url("https://example.com/uniprotkb/search")
