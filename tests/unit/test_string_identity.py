from __future__ import annotations

import pytest

from protein3d.ingestion.string_identity import (
    EnsemblAliasCandidate,
    UniProtEnsemblEvidence,
    normalize_ensembl_protein_id,
    verify_ensembl_alias_candidate,
)

pytestmark = pytest.mark.unit
ACCESSION = "A0A024R161"
ENSEMBL_ID = "ENSP00000363412"


def make_candidate(
    accession: str,
    ensembl_id: str,
    source: str = "Ensembl_UniProt",
    taxon_id: int = 9606,
) -> EnsemblAliasCandidate:
    stable_id = normalize_ensembl_protein_id(ensembl_id)
    return EnsemblAliasCandidate(f"9606.{stable_id}", accession, source, taxon_id)


def make_evidence(
    accession: str = ACCESSION,
    ensembl_id: str = ENSEMBL_ID,
    taxon_id: int = 9606,
    source: str = "UniProtKB",
) -> list[UniProtEnsemblEvidence]:
    return [UniProtEnsemblEvidence(accession, ensembl_id, taxon_id, source)]


@pytest.mark.parametrize(
    ("accession", "ensembl_id"),
    [
        ("A0A024R161", "ENSP00000363412"),
        ("A0A024R1R8", "ENSP00000491117.1"),
        ("A0A024R0Y4", "ENSP00000481091.1"),
    ],
)
def test_reviewed_pair_is_accepted(accession: str, ensembl_id: str) -> None:
    item = make_candidate(accession, ensembl_id)
    proof = make_evidence(accession, ensembl_id)
    assert verify_ensembl_alias_candidate(item, proof, expected_accession=accession)


def test_missing_evidence_is_rejected() -> None:
    item = make_candidate(ACCESSION, ENSEMBL_ID)
    assert not verify_ensembl_alias_candidate(item, [], expected_accession=ACCESSION)


@pytest.mark.parametrize("source", ["Ensembl_HGNC", "Ensembl_UniProt_extra", "STRING"])
def test_unapproved_source_is_rejected(source: str) -> None:
    item = make_candidate(ACCESSION, ENSEMBL_ID, source)
    assert not verify_ensembl_alias_candidate(
        item, make_evidence(), expected_accession=ACCESSION
    )


def test_wrong_taxon_and_accession_are_rejected() -> None:
    item = make_candidate(ACCESSION, ENSEMBL_ID, taxon_id=10090)
    assert not verify_ensembl_alias_candidate(
        item, make_evidence(), expected_accession=ACCESSION
    )
    item = make_candidate("A0A024R161_suffix", ENSEMBL_ID)
    assert not verify_ensembl_alias_candidate(
        item, make_evidence(), expected_accession=ACCESSION
    )


def test_only_terminal_numeric_version_is_normalized() -> None:
    assert normalize_ensembl_protein_id("ENSP00000491117.1") == "ENSP00000491117"
    with pytest.raises(ValueError):
        normalize_ensembl_protein_id("ENSP00000491117.1.extra")
