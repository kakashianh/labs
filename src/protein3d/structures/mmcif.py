"""PP-21 mmCIF parsing, chain sequence validation, and normalized output.

The parser intentionally uses the mmCIF label identifiers for stable chain/residue
identity and keeps author identifiers as provenance. It has no runtime dependency
on PP-13 network clients.
"""

from __future__ import annotations

import json
import re
import shlex
from array import array
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

PARSER_NAME = "protein3d-mmcif"
PARSER_VERSION = "1.0.0"
ALIGNMENT_POLICY = "semi-global-needleman-wunsch-linear-gap-v1"
MIN_IDENTITY = 0.95
MIN_PARTIAL_COVERAGE = 0.20
MIN_PARTIAL_LENGTH = 30

AA3_TO_1 = {
    "ALA": "A",
    "ARG": "R",
    "ASN": "N",
    "ASP": "D",
    "CYS": "C",
    "GLN": "Q",
    "GLU": "E",
    "GLY": "G",
    "HIS": "H",
    "ILE": "I",
    "LEU": "L",
    "LYS": "K",
    "MET": "M",
    "PHE": "F",
    "PRO": "P",
    "SER": "S",
    "THR": "T",
    "TRP": "W",
    "TYR": "Y",
    "VAL": "V",
    "MSE": "M",
    "SEC": "U",
    "PYL": "O",
    "HYP": "P",
}


class MMCIFParseError(ValueError):
    """The coordinate file is malformed or lacks required polymer/atom records."""


@dataclass(frozen=True, slots=True)
class AtomRecord:
    atom_id: str
    element: str
    atom_name: str
    alt_id: str | None
    residue_name: str
    chain_id: str
    author_chain_id: str | None
    residue_number: int
    author_residue_number: int | None
    insertion_code: str | None
    x: float
    y: float
    z: float
    occupancy: float | None
    b_factor: float | None
    model_number: int


@dataclass(frozen=True, slots=True)
class ParsedChain:
    chain_id: str
    author_chain_id: str | None
    entity_id: str
    sequence: str
    residue_start: int
    residue_end: int
    residue_count: int
    atom_count: int
    missing_residue_positions: tuple[int, ...]
    warnings: tuple[str, ...]
    atoms: tuple[AtomRecord, ...]


@dataclass(frozen=True, slots=True)
class ChainValidation:
    chain_id: str
    outcome: str
    sequence_identity: float
    canonical_coverage: float
    aligned_residues: int
    canonical_start: int | None
    canonical_end: int | None
    reason: str | None = None


def _cif_tokens(text: str) -> list[str]:
    """Tokenize standard line-oriented CIF values, including semicolon blocks."""
    tokens: list[str] = []
    lines = text.splitlines()
    index = 0
    while index < len(lines):
        line = lines[index]
        if line.startswith(";"):
            block = [line[1:]]
            index += 1
            while index < len(lines) and not lines[index].startswith(";"):
                block.append(lines[index])
                index += 1
            if index >= len(lines):
                raise MMCIFParseError("Unterminated mmCIF semicolon text field")
            tokens.append("\n".join(block))
            index += 1
            continue
        try:
            tokens.extend(shlex.split(line, comments=True, posix=True))
        except ValueError as exc:
            raise MMCIFParseError(f"Invalid mmCIF token near line {index + 1}: {exc}") from exc
        index += 1
    return tokens


def _loops(tokens: list[str]) -> list[tuple[list[str], list[list[str]]]]:
    loops: list[tuple[list[str], list[list[str]]]] = []
    index = 0
    while index < len(tokens):
        if tokens[index].lower() != "loop_":
            index += 1
            continue
        index += 1
        headers: list[str] = []
        while index < len(tokens) and tokens[index].startswith("_"):
            headers.append(tokens[index])
            index += 1
        if not headers:
            raise MMCIFParseError("mmCIF loop_ has no data headers")
        values: list[str] = []
        while index < len(tokens):
            token = tokens[index]
            if token.lower() in {"loop_", "stop_", "global_"} or token.startswith("_"):
                break
            if token.lower().startswith("data_"):
                break
            values.append(token)
            index += 1
        if len(values) % len(headers):
            raise MMCIFParseError(f"Incomplete mmCIF loop for {headers[0]}")
        rows = [
            values[offset : offset + len(headers)] for offset in range(0, len(values), len(headers))
        ]
        loops.append((headers, rows))
    return loops


def _scalar_items(tokens: list[str]) -> dict[str, str]:
    """Read scalar tag-value items outside loops, including semicolon text values."""
    items: dict[str, str] = {}
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if token.lower() == "loop_":
            index += 1
            while index < len(tokens) and tokens[index].startswith("_"):
                index += 1
            while index < len(tokens):
                value = tokens[index]
                if (
                    value.lower() in {"loop_", "stop_", "global_"}
                    or value.startswith("_")
                    or value.lower().startswith("data_")
                ):
                    break
                index += 1
            continue
        if token.startswith("_") and index + 1 < len(tokens):
            items[token] = tokens[index + 1]
            index += 2
        else:
            index += 1
    return items


def _value(row: dict[str, str], *names: str) -> str | None:
    for name in names:
        value = row.get(name)
        if value not in (None, ".", "?"):
            return value
    return None


def _int(value: str | None, field: str) -> int:
    try:
        return int(value or "")
    except ValueError as exc:
        raise MMCIFParseError(f"Invalid integer in {field}: {value!r}") from exc


def _float(value: str | None, field: str) -> float | None:
    if value is None or value in {".", "?"}:
        return None
    try:
        return float(value)
    except ValueError as exc:
        raise MMCIFParseError(f"Invalid number in {field}: {value!r}") from exc


def parse_mmcif(path: Path, *, model_number: int = 1) -> list[ParsedChain]:
    """Parse polymer chains and atom coordinates from an mmCIF file.

    First-model policy; alternate conformers are reduced deterministically by
    preferring blank/A alt IDs and then the first occurrence of each atom site.
    """
    if model_number != 1:
        raise ValueError("PP-21 currently supports the first coordinate model only")
    try:
        source = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise MMCIFParseError(f"Unable to read mmCIF file: {exc}") from exc
    tokens = _cif_tokens(source)
    loops = _loops(tokens)
    scalar_items = _scalar_items(tokens)
    entity_sequences: dict[str, str] = {}
    asym_entities: dict[str, str] = {}

    # mmCIF permits singleton categories to be expressed as tag-value pairs
    # rather than loop_ tables. AlphaFold DB uses this form for both categories.
    entity = _value(scalar_items, "_entity_poly.entity_id")
    sequence = _value(
        scalar_items,
        "_entity_poly.pdbx_seq_one_letter_code_can",
        "_entity_poly.pdbx_seq_one_letter_code",
    )
    if entity and sequence:
        entity_sequences[entity] = re.sub(r"\\s+", "", sequence).upper()

    asym = _value(scalar_items, "_struct_asym.id")
    asym_entity = _value(scalar_items, "_struct_asym.entity_id")
    if asym and asym_entity:
        asym_entities[asym] = asym_entity
    atoms_by_chain: dict[str, list[AtomRecord]] = {}
    author_ids: dict[str, str | None] = {}

    for headers, rows in loops:
        if any(header.startswith("_entity_poly.") for header in headers):
            for values in rows:
                row = dict(zip(headers, values, strict=True))
                entity = _value(row, "_entity_poly.entity_id")
                sequence = _value(
                    row,
                    "_entity_poly.pdbx_seq_one_letter_code_can",
                    "_entity_poly.pdbx_seq_one_letter_code",
                )
                if entity and sequence:
                    entity_sequences[entity] = re.sub(r"\s+", "", sequence).upper()
        elif any(header.startswith("_struct_asym.") for header in headers):
            for values in rows:
                row = dict(zip(headers, values, strict=True))
                asym = _value(row, "_struct_asym.id")
                entity = _value(row, "_struct_asym.entity_id")
                if asym and entity:
                    asym_entities[asym] = entity
        elif any(header.startswith("_atom_site.") for header in headers):
            for values in rows:
                row = dict(zip(headers, values, strict=True))
                group = _value(row, "_atom_site.group_PDB")
                if group != "ATOM":
                    continue
                chain = _value(row, "_atom_site.label_asym_id")
                seq_id = _value(row, "_atom_site.label_seq_id")
                comp = _value(row, "_atom_site.label_comp_id")
                if not chain or not seq_id or not comp:
                    continue
                if _value(row, "_atom_site.pdbx_PDB_model_num") not in (None, "1"):
                    continue
                atom_name = _value(row, "_atom_site.label_atom_id")
                atom_id = _value(row, "_atom_site.id")
                element = _value(row, "_atom_site.type_symbol")
                x = _float(_value(row, "_atom_site.Cartn_x"), "Cartn_x")
                y = _float(_value(row, "_atom_site.Cartn_y"), "Cartn_y")
                z = _float(_value(row, "_atom_site.Cartn_z"), "Cartn_z")
                if (
                    atom_name is None
                    or atom_id is None
                    or element is None
                    or x is None
                    or y is None
                    or z is None
                ):
                    continue
                author_chain = _value(row, "_atom_site.auth_asym_id")
                author_ids[chain] = author_chain
                atoms_by_chain.setdefault(chain, []).append(
                    AtomRecord(
                        atom_id=atom_id or "",
                        element=element or "",
                        atom_name=atom_name or "",
                        alt_id=_value(row, "_atom_site.label_alt_id"),
                        residue_name=comp.upper(),
                        chain_id=chain,
                        author_chain_id=author_chain,
                        residue_number=_int(seq_id, "label_seq_id"),
                        author_residue_number=(
                            _int(_value(row, "_atom_site.auth_seq_id"), "auth_seq_id")
                            if _value(row, "_atom_site.auth_seq_id") is not None
                            else None
                        ),
                        insertion_code=_value(row, "_atom_site.pdbx_PDB_ins_code"),
                        x=x,
                        y=y,
                        z=z,
                        occupancy=_float(_value(row, "_atom_site.occupancy"), "occupancy"),
                        b_factor=_float(
                            _value(row, "_atom_site.B_iso_or_equiv"),
                            "B_iso_or_equiv",
                        ),
                        model_number=1,
                    )
                )

    parsed: list[ParsedChain] = []
    for chain_id, atoms in sorted(atoms_by_chain.items()):
        entity_id = asym_entities.get(chain_id)
        if entity_id is None or entity_id not in entity_sequences:
            continue
        # Resolve alternate locations deterministically, preserving one atom/site.
        chosen: dict[tuple[int, str], AtomRecord] = {}
        for atom in atoms:
            key = (atom.residue_number, atom.atom_name)
            current = chosen.get(key)
            rank = (atom.alt_id not in (None, "A"), atom.alt_id or "")
            current_rank = (
                (current.alt_id not in (None, "A"), current.alt_id or "")
                if current
                else (True, "Z")
            )
            if current is None or rank < current_rank:
                chosen[key] = atom
        residue_names: dict[int, str] = {}
        for atom in sorted(chosen.values(), key=lambda item: item.residue_number):
            residue_names.setdefault(atom.residue_number, atom.residue_name)
        sequence = "".join(AA3_TO_1.get(name, "X") for name in residue_names.values())
        if not sequence:
            continue
        numbers = sorted(residue_names)
        missing_positions = tuple(
            position
            for position in range(1, len(entity_sequences[entity_id]) + 1)
            if position not in residue_names
        )
        unknown_residues = sorted(
            name for name in set(residue_names.values()) if name not in AA3_TO_1
        )
        warnings: list[str] = []
        if missing_positions:
            warnings.append(f"Missing polymer positions: {missing_positions}")
        if unknown_residues:
            warnings.append(
                f"Unrecognized residue names mapped to X: {', '.join(unknown_residues)}"
            )
        parsed.append(
            ParsedChain(
                chain_id=chain_id,
                author_chain_id=author_ids.get(chain_id),
                entity_id=entity_id,
                sequence=sequence,
                residue_start=numbers[0],
                residue_end=numbers[-1],
                residue_count=len(numbers),
                atom_count=len(chosen),
                missing_residue_positions=missing_positions,
                warnings=tuple(warnings),
                atoms=tuple(
                    sorted(
                        chosen.values(),
                        key=lambda item: (item.residue_number, item.atom_name),
                    )
                ),
            )
        )
    if not parsed:
        raise MMCIFParseError("No polymer chains with atom coordinates found in mmCIF")
    return parsed


def validate_chain_sequence(chain: ParsedChain, canonical_sequence: str) -> ChainValidation:
    """Semi-global alignment: free canonical termini support AFDB fragments."""
    canonical = re.sub(r"\\s+", "", canonical_sequence).upper()
    observed = re.sub(r"\\s+", "", chain.sequence).upper()
    if not canonical or not observed:
        return ChainValidation(
            chain.chain_id,
            "mismatch",
            0.0,
            0.0,
            0,
            None,
            None,
            "Canonical or observed sequence is empty",
        )

    # Linear-gap Needleman-Wunsch with free canonical N/C termini. Keep only
    # score rows; one direction byte per cell enables deterministic traceback.
    match_score, mismatch_score, gap_score = 2, -1, -2
    n, m = len(observed), len(canonical)
    previous = array("i", [0]) * (m + 1)
    directions = [bytearray(m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        directions[i][0] = 2  # consume an observed residue against a gap

    for i, observed_residue in enumerate(observed, start=1):
        current = array("i", [0]) * (m + 1)
        current[0] = i * gap_score
        for j, canonical_residue in enumerate(canonical, start=1):
            diagonal = previous[j - 1] + (
                match_score if observed_residue == canonical_residue else mismatch_score
            )
            up = previous[j] + gap_score
            left = current[j - 1] + gap_score
            best = max(diagonal, up, left)
            current[j] = best
            directions[i][j] = 1 if best == diagonal else (2 if best == up else 3)
        previous = current

    endpoint = max(range(m + 1), key=lambda position: previous[position])
    i, j = n, endpoint
    matches = aligned_columns = 0
    matched_positions: list[int] = []
    while i > 0:
        direction = directions[i][j]
        if direction == 1:
            aligned_columns += 1
            if observed[i - 1] == canonical[j - 1]:
                matches += 1
                matched_positions.append(j)
            i -= 1
            j -= 1
        elif direction == 2:
            aligned_columns += 1
            i -= 1
        elif direction == 3 and j > 0:
            aligned_columns += 1
            j -= 1
        else:
            break

    identity = matches / max(aligned_columns, 1)
    coverage = matches / max(len(canonical), 1)
    start = min(matched_positions) if matched_positions else None
    end = max(matched_positions) if matched_positions else None
    if identity == 1.0 and coverage >= 0.95:
        outcome = "exact_match"
        reason = None
    elif (
        identity >= MIN_IDENTITY
        and coverage >= MIN_PARTIAL_COVERAGE
        and matches >= MIN_PARTIAL_LENGTH
    ):
        outcome = "partial_match"
        reason = "Validated fragment covers part of the canonical sequence"
    else:
        outcome = "mismatch"
        reason = (
            f"Sequence thresholds not met (identity={identity:.4f}, "
            f"canonical_coverage={coverage:.4f})"
        )
    return ChainValidation(
        chain_id=chain.chain_id,
        outcome=outcome,
        sequence_identity=round(identity, 6),
        canonical_coverage=round(coverage, 6),
        aligned_residues=matches,
        canonical_start=start,
        canonical_end=end,
        reason=reason,
    )


def normalized_chain_record(chain: ParsedChain, validation: ChainValidation) -> dict[str, Any]:
    """Return a JSON-serializable, versioned chain/atom record."""
    return {
        "schema_version": "1.0.0",
        "parser": {"name": PARSER_NAME, "version": PARSER_VERSION},
        "chain": {
            "chain_id": chain.chain_id,
            "author_chain_id": chain.author_chain_id,
            "entity_id": chain.entity_id,
            "sequence": chain.sequence,
            "residue_start": chain.residue_start,
            "residue_end": chain.residue_end,
            "residue_count": chain.residue_count,
            "atom_count": chain.atom_count,
            "missing_residue_positions": list(chain.missing_residue_positions),
            "warnings": list(chain.warnings),
            "residue_numbering_policy": ("mmCIF label_seq_id; author_seq_id retained per atom"),
        },
        "validation": {
            **asdict(validation),
            "alignment_policy": ALIGNMENT_POLICY,
            "minimum_identity": MIN_IDENTITY,
            "minimum_partial_coverage": MIN_PARTIAL_COVERAGE,
            "minimum_partial_length": MIN_PARTIAL_LENGTH,
        },
        "atoms": [asdict(atom) for atom in chain.atoms],
    }


def write_jsonl(path: Path, records: list[dict[str, Any]]) -> None:
    """Write normalized chain records as UTF-8 JSON Lines."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as output:
        for record in records:
            output.write(json.dumps(record, sort_keys=True) + "\n")
