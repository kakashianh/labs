from __future__ import annotations

import pytest

from protein3d.ingestion import string_identity as identity

pytestmark = pytest.mark.unit
PAIRS = [
    ("A0A024R161", "ENSP00000363412"),
    ("A0A024R1R8", "ENSP00000491117.1"),
    ("A0A024R0Y4", "ENSP00000481091.1"),
]


def test_reviewed_pairs_are_accepted() -> None:
    for accession, ensembl_id in PAIRS:
        stable_id = identity.normalize_ensembl_protein_id(ensembl_id)
        candidate = identity.EnsemblAliasCandidate(
            f"9606.{stable_id}", accession, "Ensembl_UniProt", 9606
        )
        evidence = [identity.UniProtEnsemblEvidence(accession, ensembl_id, 9606, "UniProtKB")]
        assert identity.verify_ensembl_alias_candidate(
            candidate, evidence, expected_accession=accession
        )


def test_missing_evidence_is_rejected() -> None:
    candidate = identity.EnsemblAliasCandidate(
        "9606.ENSP00000363412", "A0A024R161", "Ensembl_UniProt", 9606
    )
    assert not identity.verify_ensembl_alias_candidate(
        candidate, [], expected_accession="A0A024R161"
    )


def test_wrong_source_is_rejected() -> None:
    candidate = identity.EnsemblAliasCandidate(
        "9606.ENSP00000363412", "A0A024R161", "Ensembl_HGNC", 9606
    )
    evidence = [
        identity.UniProtEnsemblEvidence(
            "A0A024R161", "ENSP00000363412", 9606, "UniProtKB"
        )
    ]
    assert not identity.verify_ensembl_alias_candidate(
        candidate, evidence, expected_accession="A0A024R161"
    )


def test_only_terminal_numeric_version_is_normalized() -> None:
    assert identity.normalize_ensembl_protein_id("ENSP00000491117.1") == "ENSP00000491117"
    with pytest.raises(ValueError):
        identity.normalize_ensembl_protein_id("ENSP00000491117.1.extra")
