from __future__ import annotations

import pytest

from protein3d.ingestion.string_identity import (
    EnsemblAliasCandidate,
    UniProtEnsemblEvidence,
    approved_evidence_by_accession,
    normalize_ensembl_protein_id,
    verify_ensembl_alias_candidate,
)

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("ENSP00000363412", "ENSP00000363412"),
        ("ENSP00000491117.1", "ENSP00000491117"),
    ],
)
def test_normalize_ensembl_protein_id_only_removes_version(raw: str, expected: str) -> None:
    assert normalize_ensembl_protein_id(raw) == expected


@pytest.mark.parametrize("raw", ["ENSG00000363412", "ENSPABC", "9606.ENSP00000363412", "ENSP1.2.3"])
def test_normalize_ensembl_protein_id_rejects_other_forms(raw: str) -> None:
    with pytest.raises(ValueError):
        normalize_ensembl_protein_id(raw)


@pytest.mark.parametrize(
    ("accession", "ensembl_id"),
    [
        ("A0A024R161", "ENSP00000363412"),
        ("A0A024R1R8", "ENSP00000491117.1"),
        ("A0A024R0Y4", "ENSP00000481091.1"),
    ],
)
def test_exact_reviewed_uniprotkb_evidence_accepts_candidate(
    accession: str, ensembl_id: str
) -> None:
    candidate = EnsemblAliasCandidate(
        string_id=f"9606.{normalize_ensembl_protein_id(ensembl_id)}",
        alias=accession,
        source="Ensembl_UniProt",
        taxon_id=9606,
    )
    evidence = [
        UniProtEnsemblEvidence(
            accession=accession,
            ensembl_protein_id=ensembl_id,
            taxon_id=9606,
            source="UniProtKB",
        )
    ]
    assert verify_ensembl_alias_candidate(
        candidate, evidence, expected_accession=accession
    )


def test_candidate_without_independent_evidence_is_rejected() -> None:
    candidate = EnsemblAliasCandidate(
        string_id="9606.ENSP00000363412",
        alias="A0A024R161",
        source="Ensembl_UniProt",
        taxon_id=9606,
    )
    assert not verify_ensembl_alias_candidate(
        candidate, [], expected_accession="A0A024R161"
    )


@pytest.mark.parametrize(
    "candidate",
    [
        EnsemblAliasCandidate("9606.ENSP00000363412", "A0A024R161", "Ensembl_HGNC", 9606),
        EnsemblAliasCandidate("9606.ENSP00000363412", "A0A024R161", "Ensembl_UniProt_extra", 9606),
        EnsemblAliasCandidate("10090.ENSP00000363412", "A0A024R161", "Ensembl_UniProt", 9606),
        EnsemblAliasCandidate("9606.ENSP00000363412", "A0A024R161_suffix", "Ensembl_UniProt", 9606),
        EnsemblAliasCandidate("9606.ENSP00000363412", "A0A024R161", "Ensembl_UniProt", 10090),
    ],
)
def test_candidate_rejects_namespace_taxonomy_or_accession_mismatch(
    candidate: EnsemblAliasCandidate,
) -> None:
    evidence = [
        UniProtEnsemblEvidence("A0A024R161", "ENSP00000363412", 9606, "UniProtKB")
    ]
    assert not verify_ensembl_alias_candidate(
        candidate, evidence, expected_accession="A0A024R161"
    )


def test_string_resolver_or_ensembl_xref_is_not_accepted_as_independent_source() -> None:
    candidate = EnsemblAliasCandidate(
        "9606.ENSP00000363412", "A0A024R161", "Ensembl_UniProt", 9606
    )
    evidence = [
        UniProtEnsemblEvidence("A0A024R161", "ENSP00000363412", 9606, "Ensembl"),
        UniProtEnsemblEvidence("A0A024R161", "ENSP00000363412", 9606, "STRING"),
    ]
    assert not verify_ensembl_alias_candidate(
        candidate, evidence, expected_accession="A0A024R161"
    )


def test_evidence_grouping_ignores_wrong_taxon_and_non_uniprot_sources() -> None:
    evidence = [
        UniProtEnsemblEvidence("A0A024R161", "ENSP00000363412", 9606, "UniProtKB"),
        UniProtEnsemblEvidence("A0A024R161", "ENSP00000363412", 10090, "UniProtKB"),
        UniProtEnsemblEvidence("A0A024R161", "ENSP00000363412", 9606, "Ensembl"),
    ]
    grouped = approved_evidence_by_accession(evidence)
    assert list(grouped) == ["A0A024R161"]
    assert len(grouped["A0A024R161"]) == 1
