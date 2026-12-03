from __future__ import annotations

import pytest

from protein3d.ingestion.string_identity import (
    EnsemblAliasCandidate,
    UniProtEnsemblEvidence,
    normalize_ensembl_protein_id,
    verify_ensembl_alias_candidate,
)

pytestmark = pytest.mark.unit


def _candidate(accession: str, ensembl_id: str) -> EnsemblAliasCandidate:
    stable_id = normalize_ensembl_protein_id(ensembl_id)
    return EnsemblAliasCandidate(
        string_id=f"9606.{stable_id}",
        alias=accession,
        source="Ensembl_UniProt",
        taxon_id=9606,
    )


@pytest.mark.parametrize(
    ("accession", "ensembl_id"),
    [
        ("A0A024R161", "ENSP00000363412"),
        ("A0A024R1R8", "ENSP00000491117.1"),
        ("A0A024R0Y4", "ENSP00000481091.1"),
    ],
)
def test_reviewed_uniprotkb_pair_is_accepted(accession: str, ensembl_id: str) -> None:
    evidence = [UniProtEnsemblEvidence(accession, ensembl_id, 9606, "UniProtKB")]
    assert verify_ensembl_alias_candidate(
        _candidate(accession, ensembl_id), evidence, expected_accession=accession
    )


def test_candidate_without_independent_evidence_is_rejected() -> None:
    assert not verify_ensembl_alias_candidate(
        _candidate("A0A024R161", "ENSP00000363412"),
        [],
        expected_accession="A0A024R161",
    )


@pytest.mark.parametrize("source", ["Ensembl_HGNC", "Ensembl_UniProt_extra", "STRING"])
def test_unapproved_source_is_rejected(source: str) -> None:
    candidate = EnsemblAliasCandidate(
        "9606.ENSP00000363412", "A0A024R161", source, 9606
    )
    evidence = [
        UniProtEnsemblEvidence("A0A024R161", "ENSP00000363412", 9606, "UniProtKB")
    ]
    assert not verify_ensembl_alias_candidate(
        candidate, evidence, expected_accession="A0A024R161"
    )


def test_wrong_taxon_or_accession_is_rejected() -> None:
    evidence = [
        UniProtEnsemblEvidence("A0A024R161", "ENSP00000363412", 9606, "UniProtKB")
    ]
    wrong_taxon = EnsemblAliasCandidate(
        "10090.ENSP00000363412", "A0A024R161", "Ensembl_UniProt", 10090
    )
    wrong_accession = EnsemblAliasCandidate(
        "9606.ENSP00000363412", "A0A024R161_suffix", "Ensembl_UniProt", 9606
    )
    assert not verify_ensembl_alias_candidate(
        wrong_taxon, evidence, expected_accession="A0A024R161"
    )
    assert not verify_ensembl_alias_candidate(
        wrong_accession, evidence, expected_accession="A0A024R161"
    )


def test_only_terminal_numeric_version_is_normalized() -> None:
    assert normalize_ensembl_protein_id("ENSP00000491117.1") == "ENSP00000491117"
    with pytest.raises(ValueError):
        normalize_ensembl_protein_id("ENSP00000491117.1.extra")
