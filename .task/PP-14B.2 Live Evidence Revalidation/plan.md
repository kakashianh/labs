# PP-14B.2 — Live Evidence Revalidation

## Objective

Revalidate the three PP-14B-approved UniProtKB → Ensembl protein cross-references against the live UniProtKB REST record before any STRING `Ensembl_UniProt` alias can enter the cohort crosswalk.

## Approved cohort gate

- GO: `A0A024R161` → `ENSP00000363412`.
- GO: `A0A024R1R8` → `ENSP00000491117` (reviewed source value `ENSP00000491117.1`).
- GO with one-to-many caveat: `A0A024R0Y4` → `ENSP00000481091` (reviewed source value `ENSP00000481091.1`).
- NO-GO remains unchanged for `A0A024QZ33`, `A0A024QZ42`, `A0A024QZP7`, `A0A024QZW4`, `A0A024QZX5`, `A0A024R0K5`, and `A0A024R214`.

## Scope

- Query only approved accessions that are actually present in the current cohort.
- Use UniProtKB REST `GET /uniprotkb/{accession}.json`; do not use Ensembl REST, STRING best-match lookup, gene symbols, or sequence similarity as proof.
- Validate response JSON shape, primary accession, organism taxonomy 9606, and exact Ensembl protein cross-reference.
- Preserve raw Ensembl identifiers; normalize only terminal numeric version suffixes for comparison.
- Record retrieval timestamp, source URL, HTTP status/outcome, SHA-256 of exact response bytes, primary accession, taxonomy, observed Ensembl IDs, and error details in the STRING quality report.
- Add only exact `Ensembl_UniProt` alias rows that pass the existing PP-14B.1 verifier with current live evidence.
- Keep normal exact `UniProt_AC` / `UniProt_ID` behavior unchanged.
- On timeout, HTTP/schema/taxonomy/identity mismatch, reject that accession's Ensembl aliases and record the reason. Do not use stale cache or fallback identity inference.
- No database schema change or persistent identity mapping write.

## Explicit non-goals

- Do not activate the seven NO-GO accessions.
- Do not change PP-15C, original accession/UUID identity, STRING release 12.5, taxon 9606, or confidence threshold 700.
- Do not run a production crawl or full-human ingestion as part of implementation.
- Do not treat a successful API response as proof unless the exact reviewed pair is present.

## Implementation steps

- [x] Record approved scope and acceptance criteria.
- [x] Implement bounded live UniProtKB retrieval with injectable transport for deterministic tests.
- [x] Validate response schema, primary accession, taxonomy, and exact reviewed Ensembl protein ID.
- [x] Integrate verified aliases into STRING crosswalk while preserving the existing UniProt alias path.
- [x] Include per-accession live evidence provenance in quality report and immutable artifact output.
- [x] Add tests for exact match, mismatch/changed data, wrong taxonomy, malformed response, HTTP failure/timeout, and fresh re-fetch (no stale cache replay).
- [x] Run lint, format, mypy, unit tests, PostgreSQL integration tests, package/CLI smoke, and Docker Compose validation (CI run 47249792066 passed).
- [ ] Review PR and CI before any separate bounded live STRING validation is approved.

## Acceptance criteria

- Only the three GO accessions can be queried by this provider; all other accessions are rejected without network calls.
- Exact source accession, primary accession, taxon 9606, exact Ensembl protein stable ID, and exact STRING alias accession must all agree.
- A source change that removes or changes the reviewed pair fails closed.
- HTTP/API/schema/taxonomy errors never authorize an alias.
- Every attempted lookup has timestamp, URL, outcome, and response checksum when response bytes exist.
- The original response bytes are hashed before JSON parsing.
- Existing `UniProt_AC` / `UniProt_ID` aliases and edge-threshold behavior are unchanged.
- No migrations, DB writes, production crawl, or full-human ingestion occur in this implementation PR.

## Operational note

Live UniProtKB revalidation occurs on each STRING crawl invocation for approved cohort accessions; no evidence cache is used, so a cache replay cannot silently authorize stale evidence. This implementation does not itself run a crawl.
