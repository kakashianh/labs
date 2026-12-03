# PP-14B.1 — Verified STRING Crosswalk

## Objective

Introduce a fail-closed, independently evidenced gate for STRING `Ensembl_UniProt` aliases. The 2026-12-03 PP-14B evidence spike supports three exact UniProtKB-to-Ensembl protein cross-references and does not support the other seven cohort accessions.

## Decision record

- GO: `A0A024R161` → `ENSP00000363412`.
- GO: `A0A024R1R8` → `ENSP00000491117.1`.
- GO with documented one-to-many caveat: `A0A024R0Y4` → `ENSP00000481091.1`.
- NO-GO: `A0A024QZ33`, `A0A024QZ42`, `A0A024QZP7`, `A0A024QZW4`, `A0A024QZX5`, `A0A024R0K5`, `A0A024R214`.

The approved evidence is a reviewed snapshot, not a substitute for live source revalidation. No production crawl is authorized by this task.

## Scope

- Add a pure, deterministic verifier for exact `Ensembl_UniProt` alias candidates.
- Require exact accession, exact taxon 9606, exact Ensembl protein stable ID, and an approved UniProtKB-derived cross-reference.
- Normalize only the Ensembl version suffix (for example `.1`) when comparing stable IDs; preserve raw values for provenance.
- Keep the existing `UniProt_AC` / `UniProt_ID` parser and current production crosswalk behavior unchanged until the verifier is wired to a revalidated evidence provider.
- Add a reviewed evidence snapshot documenting the three approved pairs and seven NO-GO accessions.
- Add unit tests for exact matching, taxonomy, namespace, and fail-closed behavior.

## Explicit non-goals

- Do not accept all `Ensembl_UniProt` rows.
- Do not infer identity from gene symbols, names, sequence similarity, STRING `get_string_ids`, or Ensembl REST xrefs alone.
- Do not alter PP-15C, original UniProt accessions, protein UUIDs, persistent mappings, database schema, STRING release 12.5, taxon 9606, or confidence threshold 700.
- Do not run STRING crawl, full-human ingestion, migrations, or production database writes.
- Do not claim the three reviewed pairs remain current indefinitely; live revalidation is a prerequisite for activation.

## Implementation steps

- [x] Record PP-14B evidence decision and exact GO/NO-GO cohort.
- [x] Add pure Ensembl stable-ID normalization and candidate verification.
- [x] Add reviewed evidence snapshot with source and caveat metadata.
- [x] Add unit tests for positive and negative cases.
- [ ] Wire verifier into STRING ingestion only after implementing bounded UniProtKB REST revalidation, response-schema validation, retry/rate-limit handling, and evidence checksum persistence.
- [ ] Add integration tests proving verification failures fail the dataset run without publishing a successful crosswalk.
- [ ] Review code and CI before any live validation.
- [ ] Obtain explicit approval before bounded STRING crawl.

## Acceptance criteria

- A candidate is accepted only if the alias source token is exactly `Ensembl_UniProt`, alias accession exactly matches the cohort accession, taxon is 9606, and the Ensembl stable ID exactly matches an approved UniProtKB cross-reference.
- Ensembl version suffix normalization is limited to a terminal numeric version and never mutates stored raw identifiers.
- Missing, mismatched, ambiguous, unsupported, or wrong-taxon evidence is rejected.
- The seven NO-GO accessions remain rejected.
- Existing production STRING mapping behavior is unchanged in this PR.
- No database writes, migrations, or live STRING crawl occur.
- Unit, lint, format, type, and full CI checks pass.

## Evidence provenance

Source: PP-14B independent identity evidence report, dated 2026-12-03, for STRING 12.5 / taxon 9606. UniProtKB REST Ensembl protein cross-references are the independent evidence source. Ensembl REST xrefs and STRING `get_string_ids` are corroboration only. The R0Y4 accession has four UniProt-side Ensembl xrefs; only the explicitly exact candidate is recorded here, and the one-to-many caveat remains visible.

## Follow-up

The next implementation increment must fetch current UniProtKB records at ingestion time and compare them to this reviewed snapshot. If the current source no longer confirms an exact pair, fail closed. Do not fall back to the seven NO-GO candidates.
