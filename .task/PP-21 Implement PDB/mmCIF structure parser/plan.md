# PP-21 — Implement PDB/mmCIF structure parser

## 1. Objective

Parse AlphaFold mmCIF/PDB files into validated structural records that downstream feature extraction can consume. Establish a verified mapping between parsed structure chains and canonical proteins, and persist confirmed mappings in `structure_protein_chains`.

## 2. Scope and dependencies

PP-13 raw structure files and manifests; PP-20 canonical protein master; PP-10 structure metadata contract; PP-12 `structure_protein_chains` relational schema.

Related plans: [PP-13](../PP-13%20Implement%20AlphaFold%20structure%20data%20crawler/plan.md) · [PP-20](../PP-20%20Generate%20protein%20master%20and%20PPI%20Parquet%20datasets/plan.md) · [PP-22](../PP-22%20Extract%20protein%20residues%20and%20atomic%20coordinates/plan.md) · [PP-23](../PP-23%20Calculate%20geometric%20and%20structural%20features/plan.md) · [PP-24](../PP-24%20Extract%20secondary%20structure%20and%20confidence%20metrics/plan.md) · [PP-25](../PP-25%20Generate%20protein%20structure%20feature%20vectors/plan.md). Coordinate residue indices, units, missingness, mapping validation, and feature versioning with these linked tasks.

### Scope boundaries

- PP-13 remains responsible for API discovery, mmCIF download, MinIO artifact storage, and source metadata persistence. Do not move chain parsing or chain association logic into the crawler.
- PP-21 owns parsing, chain identification, sequence validation, and persistence of verified chain-to-protein associations.
- Use the existing PP-12 `structure_protein_chains` table and its foreign keys/unique constraint. Introduce a schema migration only if implementation demonstrates that the existing contract cannot represent a required, explicitly justified field; document the reason before changing it.
- A row inserted from AlphaFold response metadata alone is a provisional candidate, not proof that the downloaded coordinate file contains the expected chain/sequence. Existing pre-populated rows (including the PP-13 live-sample backfill) must be revalidated against parsed mmCIF before downstream tasks treat them as verified mappings.

## 3. Step-by-step implementation and to-do

### Step 1 — Select parser and define supported structure inputs

Use the project-owned, versioned mmCIF parser for the AlphaFold input contract. No third-party parser dependency is introduced in this increment; PDB remains out of scope.

**To-do**
- [x] Pin the project-owned parser contract/version (`protein3d-mmcif` 1.0.0); support mmCIF only in this increment
- [x] Define label-chain identity and first-coordinate-model policy
- [x] Define missing polymer positions, deterministic blank/A alternate-location preference, and modified/unknown residue mapping
- [x] Resolve the canonical target through the PP-13 internal UUID and resolved UniProt accession mapping, then validate against the PP-20 canonical sequence

### Step 2 — Implement file discovery and parsing

Read only validated structure manifests and convert files into a normalized internal representation.

**To-do**
- [x] Resolve successful PP-13 JSONL records and validate S3 object key, size, and SHA-256 against manifest and PP-12 artifact metadata
- [x] Parse first model, polymer chains, residues, atoms, and Cartesian coordinates
- [x] Preserve label/auth chain IDs, label/auth residue numbering, insertion codes, and residue names
- [x] Emit per-chain warnings and isolate per-structure failures in run results
- [x] Extract the observed chain sequence and actual residue-numbering range from parsed mmCIF records; do not copy sequence ranges from AlphaFold API metadata

### Step 3 — Validate sequence and structural identity

Check parsed chain sequence against expected protein sequence and record coverage/mismatch.

**To-do**
- [x] Extract observed chain sequence with explicit standard and modified-residue mapping; unknowns become X
- [x] Compare with semi-global Needleman–Wunsch alignment (match +2, mismatch -1, gap -2; free canonical termini)
- [x] Record identity, canonical coverage, aligned canonical range, missing polymer positions, and outcome reason
- [x] Resolve and persist the project-owned protein UUID; external accessions remain provenance only
- [x] Evaluate each parsed chain independently and mark multiple qualifying chains ambiguous
- [x] Define exact (100% identity, >=95% coverage), partial (>=95% identity, >=20% coverage, >=30 matched residues), ambiguous, and mismatch outcomes
- [x] Treat AlphaFold metadata (`protein_id`, accession, `chainId`, sequence start/end) as candidate hints to validate, not as a substitute for parsing and sequence comparison

### Step 4 — Persist verified chain-to-protein associations

Persist only associations supported by parsed chain identity and sequence validation, using the existing PP-12 schema.

**To-do**
- [x] Upsert validated mappings and persist the observed label_seq_id range
- [x] Commit each structure independently and reuse the PP-12 unique key for idempotent reruns
- [x] Reject reassignment when existing PP-21 provenance verifies a different protein; provisional metadata rows may be replaced only after sequence validation
- [x] Revalidate pre-existing rows against observed mmCIF sequence and remove mismatching/ambiguous candidate associations
- [x] Persist no candidate association for ambiguous/mismatching chains and emit structured outcomes
- [x] Persist parser/alignment version, identity, coverage, outcomes, coordinate checksum, and size in JSONL and structure metadata
- [x] Roll back each failed structure transaction and report its failure independently

### Step 5 — Publish parser output

Expose normalized structure records and fixtures for feature extraction tasks.

**To-do**
- [x] Define normalized JSONL schema version 1.0.0
- [x] Add synthetic unit fixtures covering valid, incomplete, multi-chain, fragment, mismatch, and atomless/corrupt inputs
- [x] Test deterministic parsing, association persistence, idempotent reruns, conflict handling, and graceful per-structure failure
- [x] Document format, numbering, units, alignment thresholds, provenance, CLI, and limitations

## 4. Deliverables

- Parser/extractor/feature implementation and versioned output schema.
- Verified, idempotent `structure_protein_chains` persistence backed by parsed mmCIF chain sequence validation.
- Representative structural fixtures and reproducible sample artifacts.
- Documentation of units, indexing, sequence-alignment policy, mapping thresholds, provenance, tool versions, and limitations.

## 5. Acceptance criteria

- [ ] All step-level to-dos are complete.
- [ ] Residue and atom mappings remain traceable to source structures.
- [ ] Every persisted chain association is supported by parsed chain data and documented sequence validation; metadata-only hints are never treated as sufficient evidence.
- [ ] Existing provisional associations are revalidated, and ambiguous/mismatching associations are not exposed as verified mappings.
- [ ] Chain mapping persistence is transactional, conflict-aware, and idempotent.
- [ ] Units, numbering, missing-value policy, sequence alignment thresholds, and feature definitions are documented.
- [ ] Numerical and structural validation tests pass.
- [ ] Downstream consumers can load the output without custom undocumented transformations.

## 6. Testing strategy

- **Unit:** parser edge cases, coordinate transforms, formulas, alignment, chain sequence extraction, residue numbering, and missingness.
- **Integration:** raw structure manifest to normalized feature artifact, including PostgreSQL persistence and readback of verified chain associations.
- **Mapping validation:** exact match, partial/fragment match, multiple candidate chains, mismatch, ambiguous alignment, and metadata-versus-coordinate disagreement.
- **Persistence:** transaction rollback, unique-key conflict, attempted chain reassignment, and repeated-run idempotency.
- **Regression:** compare fixed structure fixtures and schema/version metadata.
- **Scientific sanity:** validate ranges, invariances, coverage, and representative structures.

## 7. Cross-task handoff

- **Upstream:** PP-13 raw structure files/manifests and candidate metadata; PP-20 canonical protein master and expected sequences; PP-12 relational schema.
- **Consumers / coordination:** PP-22, PP-23, PP-24, PP-25; coordinate mapping and residue-index semantics with all linked consumers.
- **Contract rule:** publish coordinate units, residue numbering, sequence-alignment policy, verified chain mapping semantics, feature definitions, schema version, provenance, and known limitations.

## 8. Completion notes

- Implementation branch: `feat/pp-21-mmcif-parser-validation`; PR #36.
- Parser: project-owned `protein3d-mmcif` version 1.0.0; mmCIF input and first coordinate model.
- Alignment: semi-global Needleman–Wunsch, match +2, mismatch -1, gap -2; thresholds are documented in `docs/structures/mmcif-parser.md`.
- Output: normalized JSONL schema 1.0.0, atom coordinates in source angstrom units, mmCIF `label_seq_id` as persisted residue numbering, and author numbering retained per atom.
- Persistence: existing PP-12 schema only; no migration. Successful PP-13 manifest entries are required and checked against PP-12 metadata and MinIO readback.
- Automated tests include parser fixtures and a PostgreSQL integration scenario for provisional association revalidation, mismatch removal, and idempotent reruns. Full CI results are pending.
- Live validation against the user's 10-protein PP-13 MinIO sample is not yet claimed; run it after PR review/merge and verify all chain mappings against parsed mmCIF sequences.
- Deviation: selected a narrow project-owned mmCIF parser rather than adding Biopython/Biotite to the locked environment. This keeps PP-21 dependency-free for the currently ingested AlphaFold mmCIF contract; broader PDB/mmCIF coverage remains out of scope.
