# PP-21 mmCIF parser and chain mapping

## Scope

PP-13 downloads AlphaFold DB mmCIF files, verifies their MinIO objects, and writes source metadata. PP-21 reads those stored objects, parses coordinate chains, validates each chain against the canonical UniProt sequence in `proteins.sequence`, and persists only validated `structure_protein_chains` associations. No PDB support or schema migration is introduced in this increment.

## Run

After PP-11 PostgreSQL and MinIO are healthy and PP-13 has populated structures/artifacts:

```bash
uv run --locked protein3d structure-parse \
  --manifest data/manifests/alphafold-live-sample.jsonl \
  --limit 10 --output-dir data/processed/structures
```

The default limit is 10 and the accepted range is 1–10,000. Output is JSONL, one record per parsed chain, including atom coordinates. Do not commit generated output; keep it in the configured local data/output area.

## Parsing policy

- Input: mmCIF only; the first coordinate model is selected.
- Stable chain identity: `_atom_site.label_asym_id`; author chain ID is retained separately.
- Residue identity: mmCIF `label_seq_id`; `auth_seq_id` and insertion code are retained per atom.
- The persisted residue range uses the minimum/maximum observed `label_seq_id`.
- Only polymer `ATOM` records are used for chain sequence and atom output; waters and non-polymer ligands are excluded.
- For alternate locations, blank/A conformers are preferred, then the first deterministic candidate is retained per residue/atom name.
- Standard amino acids are mapped from three-letter codes. MSE→M, SEC→U, PYL→O, and HYP→P; unrecognized residues become X.
- Missing polymer positions are reported by comparing observed `label_seq_id` values with the mmCIF entity polymer sequence length.
- Coordinates are retained in source mmCIF units (angstroms); no coordinate transform is applied.

## Sequence validation policy

A deterministic semi-global Needleman–Wunsch alignment compares the observed coordinate-chain sequence with the canonical PP-20/UniProt sequence. Canonical N/C termini are free so AlphaFold fragments can align; internal gaps are penalized.

| Parameter | Value |
|---|---:|
| Match score | +2 |
| Mismatch score | -1 |
| Gap score | -2 |
| Exact match | 100% identity and at least 95% canonical coverage |
| Partial/fragment match | at least 95% identity, at least 20% canonical coverage, and at least 30 matched residues |
| Mismatch | Does not meet either accepted outcome |
| Ambiguous | More than one chain independently meets an accepted outcome for the same expected protein |

Identity is matched residues divided by aligned columns. Canonical coverage is matched residues divided by canonical sequence length. Aligned canonical start/end are 1-based positions. These thresholds are explicit initial project policy and should be revisited with a curated validation cohort before broad production use.

## Persistence and provenance

- The existing PP-12 unique key `(structure_id, chain_id)` makes association upserts idempotent.
- Only exact/partial validated chains are associated with the internal `protein_id` UUID.
- A chain cannot overwrite an already PP-21-verified association to a different protein. A metadata-only association is provisional and may be replaced after sequence evidence.
- Ambiguous/mismatching outcomes remove an existing association for the candidate protein; no canonical mapping is retained for those outcomes.
- Per-chain outcome, identity, coverage, aligned range, reason, parser version, alignment policy, coordinate checksum, and size are stored under `structures.metadata_json.pp21_chain_validation` / `pp21_parser`.
- Each structure is committed independently. A failure rolls back that structure's association and provenance writes.
- A normalized JSONL output is written for downstream residue/feature tasks. Schema version is `1.0.0`.

## Known limitations

- Only the first model and mmCIF are supported; PDB, NMR multi-model selection, and custom model selection are not implemented.
- Unknown/modified residue names not in the explicit mapping become X and may reduce alignment identity.
- The current policy validates the expected protein carried by PP-13 metadata (or its resolved UniProt mapping); it does not discover arbitrary protein identities for unrelated chains in a complex.
- The parser is intended as a stable PP-22 handoff, not a full crystallographic/mmCIF implementation.
