"""Fail-closed verification for STRING Ensembl_UniProt alias candidates.

This module is deliberately pure: it does not perform network requests or activate
Ensembl aliases in the production crawler. Callers must supply independently
verified UniProtKB cross-reference evidence.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

HUMAN_TAXON_ID = 9606
ENSEMBL_PROTEIN_ID_PATTERN = re.compile(r"^ENSP[0-9]+(?:\.[0-9]+)?$")


@dataclass(frozen=True, slots=True)
class UniProtEnsemblEvidence:
    """An independently observed UniProtKB-to-Ensembl protein cross-reference."""

    accession: str
    ensembl_protein_id: str
    taxon_id: int
    source: str


@dataclass(frozen=True, slots=True)
class EnsemblAliasCandidate:
    """One raw STRING alias row, retaining its original source token."""

    string_id: str
    alias: str
    source: str
    taxon_id: int


def normalize_ensembl_protein_id(value: str) -> str:
    """Remove only a terminal Ensembl version suffix; reject other identifier forms."""
    candidate = value.strip()
    if not ENSEMBL_PROTEIN_ID_PATTERN.fullmatch(candidate):
        raise ValueError(f"Invalid Ensembl protein stable ID: {value!r}")
    return candidate.split(".", maxsplit=1)[0]


def verify_ensembl_alias_candidate(
    candidate: EnsemblAliasCandidate,
    evidence: Iterable[UniProtEnsemblEvidence],
    *,
    expected_accession: str,
    expected_taxon_id: int = HUMAN_TAXON_ID,
) -> bool:
    """Return True only for an exact alias backed by exact UniProtKB xref evidence.

    No gene-symbol, name, substring, best-match, or sequence-based inference is used.
    """
    if candidate.taxon_id != expected_taxon_id or expected_taxon_id != HUMAN_TAXON_ID:
        return False
    if candidate.source.strip().casefold() != "ensembl_uniprot":
        return False
    if candidate.alias.strip() != expected_accession:
        return False

    prefix = f"{expected_taxon_id}."
    if not candidate.string_id.startswith(prefix):
        return False
    string_protein_id = candidate.string_id[len(prefix) :]
    try:
        candidate_stable_id = normalize_ensembl_protein_id(string_protein_id)
    except ValueError:
        return False

    for item in evidence:
        if item.source.strip().casefold() != "uniprotkb":
            continue
        if item.accession != expected_accession or item.taxon_id != expected_taxon_id:
            continue
        try:
            evidence_stable_id = normalize_ensembl_protein_id(item.ensembl_protein_id)
        except ValueError:
            continue
        if evidence_stable_id == candidate_stable_id:
            return True
    return False


def approved_evidence_by_accession(
    evidence: Iterable[UniProtEnsemblEvidence],
) -> dict[str, tuple[UniProtEnsemblEvidence, ...]]:
    """Group validated UniProtKB evidence by exact accession without guessing."""
    grouped: dict[str, list[UniProtEnsemblEvidence]] = {}
    for item in evidence:
        if item.taxon_id != HUMAN_TAXON_ID or item.source.strip().casefold() != "uniprotkb":
            continue
        normalize_ensembl_protein_id(item.ensembl_protein_id)
        grouped.setdefault(item.accession, []).append(item)
    return {accession: tuple(items) for accession, items in grouped.items()}
