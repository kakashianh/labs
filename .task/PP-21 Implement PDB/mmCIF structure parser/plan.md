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

Choose Biopython/Biotite parser strategy and explicitly support mmCIF first, with PDB only if required.

**To-do**
- [ ] Pin parser library and supported format versions
- [ ] Define chain selection and model selection policy
- [ ] Define handling for missing atoms, alternate locations, and modified residues
- [ ] Map structure accession to canonical protein accession through PP-13 metadata and PP-20 canonical protein records

### Step 2 — Implement file discovery and parsing

Read only validated structure manifests and convert files into a normalized internal representation.

**To-do**
- [ ] Resolve file URI and checksum from manifest
- [ ] Parse model, chain, residue, atom, and coordinate data
- [ ] Preserve chain IDs, residue numbering, insertion codes, and residue names
- [ ] Capture parse warnings and failures per structure
- [ ] Extract the observed chain sequence and the actual residue-numbering range from parsed mmCIF records; do not blindly copy sequence range values from AlphaFold API metadata

### Step 3 — Validate sequence and structural identity

Check parsed chain sequence against expected protein sequence and record coverage/mismatch.

**To-do**
- [ ] Extract amino-acid sequence per chain using a documented policy for modified/unknown residues
- [ ] Compare against PP-20/UniProt sequence using a documented alignment policy
- [ ] Record sequence identity, coverage, aligned ranges, missing residues, and mismatch reason
- [ ] Resolve the expected internal `protein_id` from canonical PP-20 identity and the PP-13 metadata; never use an external accession as an internal key
- [ ] Avoid silently assigning a multi-chain structure to the wrong protein; evaluate every candidate chain independently
- [ ] Define explicit acceptance thresholds and outcomes for exact match, acceptable partial/fragment match, ambiguous match, and mismatch
- [ ] Treat AlphaFold metadata (`protein_id`, accession, `chainId`, sequence start/end) as candidate hints to validate, not as a substitute for parsing and sequence comparison

### Step 4 — Persist verified chain-to-protein associations

Persist only associations supported by parsed chain identity and sequence validation, using the existing PP-12 schema.

**To-do**
- [ ] Insert or update `structure_protein_chains` with the parsed `structure_id`, verified internal `protein_id`, actual `chain_id`, and residue range derived from the parser's documented numbering policy
- [ ] Make association persistence transactional and idempotent under the existing unique key `(structure_id, chain_id)`
- [ ] Ensure a chain cannot be silently reassigned to a different protein; detect conflicting existing associations and resolve them only from validation evidence
- [ ] Revalidate pre-existing/provisional associations from metadata-only backfills; retain or update them only after validation succeeds
- [ ] Do not create a canonical association for ambiguous or mismatching chains; emit a structured per-chain outcome and reason instead
- [ ] Persist validation provenance (parser version, alignment policy/version, identity, coverage, and validation outcome) in the parser output/structure metadata so downstream consumers can distinguish verified results from source hints
- [ ] Roll back association writes when parsing, validation, or persistence fails for the structure; do not leave partially updated chain mappings

### Step 5 — Publish parser output

Expose normalized structure records and fixtures for feature extraction tasks.

**To-do**
- [ ] Define parser output schema and version, including chain mapping validation fields
- [ ] Add fixtures for valid, incomplete, multi-chain, fragment, sequence-mismatch, and corrupt files
- [ ] Test deterministic parsing, association persistence, idempotent reruns, conflict handling, and graceful failure
- [ ] Document supported formats and known limitations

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

Record parser/tool versions, parameters, alignment thresholds, artifact URIs, sample protein accessions, verified chain associations, test results, and deviations. Explicitly report how metadata-only provisional associations were revalidated or rejected.
