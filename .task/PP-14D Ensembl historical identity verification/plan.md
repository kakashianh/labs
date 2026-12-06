# PP-14D — Verify historical Ensembl identity for STRING 12.5 aliases

## Status

- Type: evidence-only investigation
- Target branch: `project/Protein3D-PPI`
- Scope: the seven human UniProt accessions currently rejected by the exact STRING identity policy
- Writes to application data: prohibited
- Implementation changes: out of scope

## Context

The PP-14B.4 STRING 12.5 crawl used the checksum-verified aliases artifact:

- Dataset run: `bf341273-ba02-49a4-bd0d-546b4e3ab3cb`
- Aliases SHA-256: `b65f730b993ed0c1bd72edf4565d3d425db42861101b29699704810e8f125680`

For each of the seven accessions below, the artifact contains exactly one `Ensembl_UniProt` alias, but its Ensembl protein ID does not exactly match the live UniProt REST cross-reference collected in PP-14C.

| UniProt accession | STRING 12.5 alias ENSP |
|---|---|
| `A0A024QZ33` | `ENSP00000247026` |
| `A0A024QZ42` | `ENSP00000264933` |
| `A0A024QZP7` | `ENSP00000378699` |
| `A0A024QZW4` | `ENSP00000368981` |
| `A0A024QZX5` | `ENSP00000484343` |
| `A0A024R0K5` | `ENSP00000221992` |
| `A0A024R214` | `ENSP00000477715` |

The corresponding current UniProt live responses were verified as human (taxon 9606), exact primary accessions, with current Ensembl xrefs. This establishes an identifier disagreement; it does not establish that the STRING aliases are incorrect. Historical Ensembl identifiers, changed translations, or release drift remain possible explanations.

## Objective

Determine, with reproducible source evidence, whether each STRING alias ENSP:

1. resolves as a current human Ensembl protein;
2. is an archived/retired Ensembl identifier and, if so, what archive metadata identifies its replacement or last known release;
3. has Ensembl cross-references to UniProt, and whether any cross-reference identifies the exact accession in the table;
4. can be tied to the Ensembl release or source snapshot used to produce STRING 12.5 aliases.

The investigation must distinguish current identifier resolution from historical identity proof. An archive replacement or a matching gene symbol alone is not sufficient to approve an identity mapping.

## Investigation procedure

### 1. Reproduce the exact input

- Read the seven alias pairs from the immutable PP-14B.4 evidence/report.
- Confirm the aliases artifact URI and SHA-256 against the recorded artifact metadata.
- Do not re-download or replace the artifact as part of this task.

### 2. Query Ensembl REST read-only

For each ENSP, collect and preserve raw response metadata for:

- `GET /lookup/id/{id}?species=homo_sapiens`
- `GET /archive/id/{id}`
- `GET /xrefs/id/{id}`

Record HTTP status, response hash, species, object type, current/archive status, replacement/latest identifier, Ensembl release where returned, and all UniProt-related xrefs. Rate-limit requests and use explicit timeouts.

### 3. Establish STRING 12.5 provenance

Inspect authoritative STRING 12.5 release documentation or metadata for the Ensembl release / mapping snapshot behind the aliases file. Record the exact source and date/version if explicitly documented.

If STRING does not publish enough provenance to establish the relevant Ensembl release, record this as an evidence gap. Do not infer a release from the crawl date or current Ensembl metadata.

### 4. Compare identities conservatively

For every accession/ENSP pair, classify the result as one of:

- `EXACT_CURRENT_XREF`: Ensembl directly cross-references the exact UniProt accession.
- `EXACT_ARCHIVED_XREF`: authoritative archived evidence directly links the archived ENSP to the exact UniProt accession.
- `RETIRED_WITHOUT_IDENTITY_PROOF`: an archive/replacement is found, but the exact UniProt identity is not proven.
- `CONFLICTING_XREF`: Ensembl cross-references another UniProt accession.
- `NO_ENOUGH_EVIDENCE`: endpoints or release provenance do not establish identity.

A gene-level match, gene symbol, sequence similarity, or archive replacement alone must never be promoted to an exact protein identity.

## Deliverables

Save durable evidence under `data/reports/`:

- `pp14d-ensembl-identity-evidence.json`: raw endpoint results and response hashes.
- `pp14d-ensembl-identity-evidence.log`: command output and exit status.
- `pp14d-string-release-provenance.md`: source-backed STRING 12.5 mapping-release findings and unresolved gaps.
- `pp14d-identity-decision.md`: one row per accession with evidence references, classification, and rationale.

Reports must include collection timestamp (UTC), endpoint URLs, HTTP statuses, and any failures. Preserve raw responses; do not silently normalize away conflicting or missing fields.

## Safety and non-goals

This task is read-only except for writing local evidence reports. It must not:

- modify application source code, tests, migrations, or configuration;
- write to PostgreSQL, MinIO, caches, or checkpoints;
- run `string-crawl`, UniProt resolution, GO ingestion, or any other ingestion command;
- modify `APPROVED_ENSEMBL_BY_ACCESSION` or any allowlist;
- loosen exact matching, add gene-symbol/alias fallbacks, or use sequence similarity;
- rewrite historical dataset runs or reassign protein UUIDs.

## Acceptance criteria

- All seven input pairs are checked against all three Ensembl REST endpoints, with failures explicitly recorded.
- STRING 12.5 release provenance is either supported by an authoritative source or explicitly marked unavailable.
- Each pair receives exactly one conservative classification with supporting evidence.
- No identity is approved solely from a gene-level match, symbol, sequence similarity, or archive replacement.
- The report explicitly states whether the evidence is sufficient to propose a separate allowlist change; this task itself does not make that change.
- No application data or ingestion state is modified.

## Next decision

Only if one or more pairs reach `EXACT_CURRENT_XREF` or `EXACT_ARCHIVED_XREF` should a separate implementation proposal be prepared. That proposal must include accession-specific evidence, policy impact, regression tests, and a new explicit approval before code or ingestion changes.
