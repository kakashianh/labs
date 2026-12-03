from __future__ import annotations

import pytest

from protein3d.ingestion import string_identity as identity

pytestmark = pytest.mark.unit
VERIFY = identity.verify_ensembl_alias_candidate
ACCESSION = "A0A024R161"
ENSEMBL_ID = "ENSP00000363412"
PAIRS = (
    ("A0A024R161", "ENSP00000363412"),
    ("A0A024R1R8", "ENSP00000491117.1"),
    ("A0A024R0Y4", "ENSP00000481091.1"),
)


def make_candidate(accession: str, ensembl_id: str) -> identity.EnsemblAliasCandidate:
    stable_id = identity.normalize_ensembl_protein_id(ensembl_id)
    return identity.EnsemblAliasCandidate(
        f"9606.{stable_id}", accession, "Ensembl_UniProt", 9606
    )


def test_reviewed_pairs_are_accepted() -> None:
    for accession, ensembl_id in PAIRS:
        candidate = make_candidate(accession, ensembl_id)
        proof = [
            identity.UniProtEnsemblEvidence(accession, ensembl_id, 9606, "UniProtKB")
        ]
        assert VERIFY(candidate, proof, expected_accession=accession)


def test_missing_evidence_is_rejected() -> None:
    candidate = make_candidate(ACCESSION, ENSEMBL_ID)
    assert not VERIFY(candidate, [], expected_accession=ACCESSION)


def test_unapproved_source_is_rejected() -> None:
    candidate = identity.EnsemblAliasCandidate(
        "9606.ENSP00000363412", ACCESSION, "Ensembl_HGNC", 9606
    )
    proof = [
        identity.UniProtEnsemblEvidence(ACCESSION, ENSEMBL_ID, 9606, "UniProtKB")
    ]
    assert not VERIFY(candidate, proof, expected_accession=ACCESSION)


def test_wrong_taxon_and_accession_are_rejected() -> None:
    proof = [
        identity.UniProtEnsemblEvidence(ACCESSION, ENSEMBL_ID, 9606, "UniProtKB")
    ]
    wrong_taxon = identity.EnsemblAliasCandidate(
        "10090.ENSP00000363412", ACCESSION, "Ensembl_UniProt", 10090
    )
    wrong_accession = identity.EnsemblAliasCandidate(
        "9606.ENSP00000363412", "A0A024R161_suffix", "Ensembl_UniProt", 9606
    )
    assert not VERIFY(wrong_taxon, proof, expected_accession=ACCESSION)
    assert not VERIFY(wrong_accession, proof, expected_accession=ACCESSION)


def test_only_terminal_numeric_version_is_normalized() -> None:
    assert identity.normalize_ensembl_protein_id("ENSP00000491117.1") == "ENSP00000491117"
    with pytest.raises(ValueError):
        identity.normalize_ensembl_protein_id("ENSP00000491117.1.extra")
