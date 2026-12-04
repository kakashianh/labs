from __future__ import annotations

import json

import pytest

from protein3d.ingestion import string_identity
from protein3d.ingestion import uniprot_live_evidence as live

pytestmark = pytest.mark.unit


def _payload(accession: str, taxon: int = 9606, ensembl_id: str = "ENSP00000363412") -> bytes:
    return json.dumps(
        {
            "primaryAccession": accession,
            "organism": {"taxonId": taxon},
            "uniProtKBCrossReferences": [
                {
                    "database": "Ensembl",
                    "properties": [{"key": "ProteinId", "value": ensembl_id}],
                }
            ],
        }
    ).encode()


def test_live_exact_pair_is_verified_and_checksummed() -> None:
    raw = _payload("A0A024R161")
    result, evidence = live.revalidate_accession(
        "A0A024R161", transport=lambda _url, _timeout: (200, raw)
    )
    assert result.outcome == "verified"
    assert result.response_sha256
    assert evidence == (
        string_identity.UniProtEnsemblEvidence(
            "A0A024R161", "ENSP00000363412", 9606, "UniProtKB"
        ),
    )


def test_changed_ensembl_cross_reference_fails_closed() -> None:
    result, evidence = live.revalidate_accession(
        "A0A024R161",
        transport=lambda _url, _timeout: (
            200,
            _payload("A0A024R161", ensembl_id="ENSP00000999999"),
        ),
    )
    assert result.outcome == "identity_mismatch"
    assert evidence == ()


def test_wrong_taxonomy_fails_closed() -> None:
    result, evidence = live.revalidate_accession(
        "A0A024R161",
        transport=lambda _url, _timeout: (200, _payload("A0A024R161", taxon=10090)),
    )
    assert result.outcome == "identity_mismatch"
    assert evidence == ()


def test_primary_accession_mismatch_fails_closed() -> None:
    result, evidence = live.revalidate_accession(
        "A0A024R161", transport=lambda _url, _timeout: (200, _payload("P06493"))
    )
    assert result.outcome == "identity_mismatch"
    assert evidence == ()


def test_malformed_json_fails_closed() -> None:
    result, evidence = live.revalidate_accession(
        "A0A024R161", transport=lambda _url, _timeout: (200, b"{bad-json")
    )
    assert result.outcome == "request_failed"
    assert evidence == ()


def test_http_failure_retries_then_fails_closed() -> None:
    calls = 0

    def transport(_url: str, _timeout: float) -> tuple[int, bytes]:
        nonlocal calls
        calls += 1
        return 503, b"unavailable"

    result, evidence = live.revalidate_accession(
        "A0A024R161", transport=transport, sleep=lambda _delay: None
    )
    assert calls == 3
    assert result.outcome == "request_failed"
    assert evidence == ()


def test_unapproved_accession_is_never_requested() -> None:
    calls = 0

    def transport(_url: str, _timeout: float) -> tuple[int, bytes]:
        nonlocal calls
        calls += 1
        return 200, _payload("A0A024QZ33")

    result, evidence = live.revalidate_accession("A0A024QZ33", transport=transport)
    assert result.outcome == "not_approved"
    assert evidence == ()
    assert calls == 0


def test_each_invocation_fetches_live_instead_of_replaying_cache() -> None:
    calls = 0

    def transport(_url: str, _timeout: float) -> tuple[int, bytes]:
        nonlocal calls
        calls += 1
        return 200, _payload("A0A024R161")

    for _ in range(2):
        live.revalidate_accession("A0A024R161", transport=transport)
    assert calls == 2


def test_alias_requires_exact_live_evidence() -> None:
    evidence = (
        string_identity.UniProtEnsemblEvidence(
            "A0A024R161", "ENSP00000363412", 9606, "UniProtKB"
        ),
    )
    assert live.verified_string_alias(
        string_id="9606.ENSP00000363412",
        alias="A0A024R161",
        source="Ensembl_UniProt",
        taxon_id=9606,
        accession="A0A024R161",
        evidence=evidence,
    )
    assert not live.verified_string_alias(
        string_id="9606.ENSP00000363412",
        alias="A0A024R161",
        source="Ensembl_HGNC",
        taxon_id=9606,
        accession="A0A024R161",
        evidence=evidence,
    )
