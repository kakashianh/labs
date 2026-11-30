"""Unit tests for the PP-21 mmCIF parser and chain sequence validation."""

from __future__ import annotations

from pathlib import Path

import pytest

from protein3d.structures.mmcif import (
    MMCIFParseError,
    parse_mmcif,
    validate_chain_sequence,
)

AA1_TO_3 = {
    "A": "ALA",
    "C": "CYS",
    "D": "ASP",
    "E": "GLU",
    "F": "PHE",
    "G": "GLY",
    "H": "HIS",
    "I": "ILE",
    "K": "LYS",
    "L": "LEU",
    "M": "MET",
    "N": "ASN",
    "P": "PRO",
    "Q": "GLN",
    "R": "ARG",
    "S": "SER",
    "T": "THR",
    "V": "VAL",
    "W": "TRP",
    "Y": "TYR",
}


def _mmcif(sequence: str, *, chain: str = "A", omit_positions: set[int] | None = None) -> str:
    atom_headers = [
        "_atom_site.group_PDB",
        "_atom_site.id",
        "_atom_site.type_symbol",
        "_atom_site.label_atom_id",
        "_atom_site.label_alt_id",
        "_atom_site.label_comp_id",
        "_atom_site.label_asym_id",
        "_atom_site.label_entity_id",
        "_atom_site.label_seq_id",
        "_atom_site.auth_seq_id",
        "_atom_site.auth_comp_id",
        "_atom_site.auth_asym_id",
        "_atom_site.Cartn_x",
        "_atom_site.Cartn_y",
        "_atom_site.Cartn_z",
        "_atom_site.occupancy",
        "_atom_site.B_iso_or_equiv",
        "_atom_site.pdbx_PDB_model_num",
        "_atom_site.pdbx_PDB_ins_code",
    ]
    rows = []
    omitted = omit_positions or set()
    for index, amino_acid in enumerate(sequence, start=1):
        if index in omitted:
            continue
        residue = AA1_TO_3[amino_acid]
        rows.append(
            f"ATOM {index} C CA . {residue} {chain} 1 {index} {index} "
            f"{residue} {chain} {index}.0 2.0 3.0 1.0 80.0 1 ."
        )
    return "\n".join(
        [
            "data_test",
            "loop_",
            "_entity_poly.entity_id",
            "_entity_poly.type",
            "_entity_poly.pdbx_seq_one_letter_code_can",
            f"1 'polypeptide(L)' {sequence}",
            "#",
            "loop_",
            "_struct_asym.id",
            "_struct_asym.entity_id",
            f"{chain} 1",
            "#",
            "loop_",
            *atom_headers,
            *rows,
            "#",
        ]
    )


@pytest.mark.unit
def test_parse_mmcif_extracts_chain_sequence_residue_range_and_atoms(tmp_path: Path) -> None:
    sequence = "ACDEFGHIKLMNPQRSTVWYACDEFGHIKL"
    path = tmp_path / "model.cif"
    path.write_text(_mmcif(sequence), encoding="utf-8")

    chains = parse_mmcif(path)

    assert chains == parse_mmcif(path)
    assert len(chains) == 1
    chain = chains[0]
    assert chain.chain_id == "A"
    assert chain.author_chain_id == "A"
    assert chain.sequence == sequence
    assert chain.residue_start == 1
    assert chain.residue_end == len(sequence)
    assert chain.residue_count == len(sequence)
    assert chain.atom_count == len(sequence)
    assert chain.atoms[0].x == 1.0
    assert chain.atoms[-1].residue_number == len(sequence)


@pytest.mark.unit
def test_parse_mmcif_supports_scalar_entity_and_asym_metadata(tmp_path: Path) -> None:
    sequence = "ACDEFGHIKLMNPQRSTVWYACDEFGHIKL"
    content = _mmcif(sequence)
    content = content.replace(
        "loop_\\n_entity_poly.entity_id\\n_entity_poly.type\\n"
        "_entity_poly.pdbx_seq_one_letter_code_can\\n"
        f"1 'polypeptide(L)' {sequence}\\n#",
        "_entity_poly.entity_id 1\\n"
        "_entity_poly.type 'polypeptide(L)'\\n"
        "_entity_poly.pdbx_seq_one_letter_code_can\\n"
        f";{sequence}\\n;\\n#",
    )
    content = content.replace(
        "loop_\\n_struct_asym.id\\n_struct_asym.entity_id\\nA 1\\n#",
        "_struct_asym.entity_id 1\\n_struct_asym.id A\\n#",
    )
    path = tmp_path / "scalar-metadata.cif"
    path.write_text(content, encoding="utf-8")

    chains = parse_mmcif(path)

    assert len(chains) == 1
    assert chains[0].chain_id == "A"
    assert chains[0].entity_id == "1"
    assert chains[0].sequence == sequence
    assert chains[0].atom_count == len(sequence)


@pytest.mark.unit
def test_exact_sequence_is_accepted(tmp_path: Path) -> None:
    sequence = "ACDEFGHIKLMNPQRSTVWYACDEFGHIKL"
    path = tmp_path / "exact.cif"
    path.write_text(_mmcif(sequence), encoding="utf-8")
    chain = parse_mmcif(path)[0]

    result = validate_chain_sequence(chain, sequence)

    assert result.outcome == "exact_match"
    assert result.sequence_identity == 1.0
    assert result.canonical_coverage == 1.0


@pytest.mark.unit
def test_fragment_is_accepted_as_partial_match(tmp_path: Path) -> None:
    canonical = "ACDEFGHIKLMNPQRSTVWYACDEFGHIKLMNPQRSTVWY"
    fragment = canonical[5:35]
    path = tmp_path / "fragment.cif"
    path.write_text(_mmcif(fragment), encoding="utf-8")
    chain = parse_mmcif(path)[0]

    result = validate_chain_sequence(chain, canonical)

    assert result.outcome == "partial_match"
    assert result.sequence_identity == 1.0
    assert result.canonical_coverage > 0.7


@pytest.mark.unit
def test_unrelated_sequence_is_rejected(tmp_path: Path) -> None:
    sequence = "ACDEFGHIKLMNPQRSTVWYACDEFGHIKL"
    path = tmp_path / "mismatch.cif"
    path.write_text(_mmcif("W" * len(sequence)), encoding="utf-8")
    chain = parse_mmcif(path)[0]

    result = validate_chain_sequence(chain, sequence)

    assert result.outcome == "mismatch"
    assert result.sequence_identity < 0.95


@pytest.mark.unit
def test_corrupt_or_atomless_mmcif_fails_explicitly(tmp_path: Path) -> None:
    path = tmp_path / "empty.cif"
    path.write_text("data_empty\n#", encoding="utf-8")

    with pytest.raises(MMCIFParseError, match="No polymer chains"):
        parse_mmcif(path)


@pytest.mark.unit
def test_incomplete_chain_reports_missing_polymer_positions(tmp_path: Path) -> None:
    sequence = "ACDEFGHIKLMNPQRSTVWYACDEFGHIKL"
    path = tmp_path / "incomplete.cif"
    path.write_text(_mmcif(sequence, omit_positions={5, 12}), encoding="utf-8")

    chain = parse_mmcif(path)[0]

    assert chain.residue_count == len(sequence) - 2
    assert chain.sequence == sequence[:4] + sequence[5:11] + sequence[12:]
    assert chain.missing_residue_positions == (5, 12)


@pytest.mark.unit
def test_multichain_mmcif_keeps_each_chain_separate(tmp_path: Path) -> None:
    sequence = "ACDEFGHIKLMNPQRSTVWYACDEFGHIKL"
    path = tmp_path / "multichain.cif"
    path.write_text(
        _mmcif(sequence, chain="A") + chr(10) + _mmcif(sequence, chain="B"),
        encoding="utf-8",
    )

    chains = parse_mmcif(path)

    assert [chain.chain_id for chain in chains] == ["A", "B"]
    assert all(chain.sequence == sequence for chain in chains)
