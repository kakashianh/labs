# PP-14B.3 — Isolated Live Identity Validation

## Objective

Provide a read-only operational command that independently validates the three PP-14B-approved UniProtKB → Ensembl → STRING alias pairs against the pinned STRING 12.5 human alias artifact, without running STRING interaction ingestion or mutating PostgreSQL.

The command must produce a deterministic, auditable JSONL report and must fail closed.

## Approved identity gate

| UniProt accession | Expected Ensembl protein ID | Decision |
|---|---|---|
| `A0A024R161` | `ENSP00000363412` | GO |
| `A0A024R1R8` | `ENSP00000491117` (source value `ENSP00000491117.1`) | GO |
| `A0A024R0Y4` | `ENSP00000481091` (source value `ENSP00000481091.1`) | GO; retain one-to-many caveat |

The following seven accessions remain NO-GO and must never be sent to UniProtKB by this command:

- `A0A024QZ33`
- `A0A024QZ42`
- `A0A024QZP7`
- `A0A024QZW4`
- `A0A024QZX5`
- `A0A024R0K5`
- `A0A024R214`

The approved list and expected Ensembl IDs must come from the existing PP-14B.2 allowlist; do not duplicate an independently editable allowlist.

## Scope and command contract

Add a dedicated CLI command, proposed name:

```bash
uv run --locked protein3d string-identity-validate \
  --sample-limit 10 \
  --aliases-file data/cache/string/12.5/9606.protein.aliases.txt.gz \
  --expected-aliases-sha256 b65f730b993ed0c1bd72edf4565d3d425db42861101b29699704810e8f125680 \
  --output data/reports/string-identity-validation.jsonl
```

The command must:

1. Build the current eligible PP-12A/PP-15 canonical cohort using the existing cohort-selection rules, with a read-only database transaction. Preserve original protein UUID association in the report.
2. Select only the three allowlisted accessions that are present in that cohort.
3. Read the caller-supplied, already downloaded STRING 12.5 taxon 9606 aliases artifact. Do not download any STRING resource in this command.
4. Verify the alias artifact checksum before parsing. Require an explicit expected SHA-256 (or an equally strict pinned-artifact reference); do not silently accept a different file. The PP-14B evidence snapshot recorded SHA-256 `b65f730b993ed0c1bd72edf4565d3d425db42861101b29699704810e8f125680`; use it only when the supplied artifact is confirmed to be that exact snapshot.
5. Re-fetch the approved accession records from live UniProtKB using the existing PP-14B.2 bounded transport and validation implementation. Do not use an evidence cache.
6. Parse only exact `Ensembl_UniProt` namespace rows for taxon 9606 from the supplied alias artifact. Do not accept substring matches, suffix-stripped gene symbols, `Ensembl`/other namespaces, or best-match lookup results.
7. Apply the existing PP-14B.1 exact verifier to require agreement among the cohort accession, live UniProtKB primary accession, taxonomy 9606, reviewed Ensembl protein stable ID, and STRING alias row.
8. Emit one JSONL record per cohort accession, including explicit `not_approved_not_queried` outcomes for the seven NO-GO accessions. The seven NO-GO records must not cause network calls.
9. Return a non-zero exit code if any approved accession present in the cohort fails live verification, the alias artifact checksum fails, or report writing fails.

## Report contract

Each record must include, where applicable:

- run timestamp and validation schema version;
- STRING release and taxonomy ID;
- original cohort accession, canonical accession, and protein UUID;
- policy decision (`GO` / `NO_GO`) and outcome;
- expected Ensembl stable ID and raw observed Ensembl IDs;
- matching STRING protein IDs and exact alias source namespace;
- UniProtKB source URL, retrieval timestamp, HTTP status, response SHA-256, primary accession, taxon ID, and error detail;
- supplied alias artifact path, byte size, and SHA-256;
- explicit reason code for verified, absent alias, identity mismatch, wrong taxonomy, malformed response, request failure, checksum mismatch, or not queried.

Do not store raw UniProtKB response bodies or credentials in the report. Preserve the raw Ensembl identifiers in evidence; normalize only the terminal numeric version suffix for equality checks.

## Safety boundaries

- No STRING `protein.links.detailed` download, parsing, or interaction processing.
- No STRING crawl, crosswalk publication, edge generation, or dataset-run/job creation.
- No PostgreSQL INSERT/UPDATE/DELETE/DDL; database access is read-only and limited to obtaining the cohort snapshot.
- No MinIO writes or artifact publication; report is written only to the requested local output path.
- No migrations, schema changes, or changes to PP-15C resolution/canonical identity behavior.
- Keep STRING release 12.5, taxonomy 9606, confidence threshold 700, and the existing seven NO-GO decisions unchanged.
- Do not query the seven NO-GO accessions; do not use gene symbols, sequence similarity, Ensembl REST, STRING best-match resolver, or fallback inference.
- Do not silently download or substitute a missing aliases artifact.

## Implementation steps

- [x] Add the isolated CLI command and argument validation.
- [x] Reuse the existing cohort selection logic without invoking ingestion-run/job creation; enforce read-only transaction semantics.
- [x] Require and verify the supplied STRING aliases artifact and its expected SHA-256 before parsing.
- [x] Reuse PP-14B.2 live UniProtKB revalidation and PP-14B.1 exact alias verification.
- [x] Emit auditable JSONL records for approved and NO-GO cohort members.
- [x] Ensure the command cannot call STRING links download, crawler, publication, MinIO, or database write paths.
- [x] Add unit tests for allowlist gating, no network calls for NO-GO accessions, alias namespace filtering, exact reviewed-ID match, missing/mismatched aliases, checksum mismatch, API failure, and report serialization.
- [x] Add PostgreSQL integration coverage proving the cohort query is read-only and no dataset run/job or mapping rows are created/updated.
- [x] Add CLI smoke coverage for valid arguments; checksum and missing-artifact failures are covered at service level.
- [x] Run Ruff lint/format, Mypy, unit tests, PostgreSQL integration tests, package/CLI smoke, and Docker Compose validation (CI run 47254052440: success).
- [ ] Review CI and operational command contract before any live run.

## Acceptance criteria

- Only allowlisted accessions present in the current cohort trigger UniProtKB requests.
- All seven NO-GO accessions are explicitly reported as not queried and generate zero network calls.
- The alias artifact checksum is verified before any identity result is accepted.
- Only exact `Ensembl_UniProt` aliases from taxon 9606 are considered.
- Each GO decision requires an exact live UniProtKB primary accession, taxonomy, Ensembl protein cross-reference, and STRING alias match.
- Any failed or changed live evidence fails closed and cannot authorize an alias.
- Running the command leaves database row counts and existing dataset-run/job state unchanged.
- No STRING interaction resource is downloaded or processed.
- The JSONL report contains sufficient provenance to reproduce and audit every decision.
- The normal `string-crawl` behavior and existing `UniProt_AC` / `UniProt_ID` path remain unchanged.

## Out of scope

- Activating any of the seven NO-GO accessions.
- Changing cohort identity policy or remapping proteins to Swiss-Prot representatives.
- Running a production STRING crawl or full-human ingestion.
- Persisting identity evidence or adding database tables.
- Expanding the validation to other STRING releases or taxa.
