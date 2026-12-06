# PP-14E supplemental finding — STRING alias node-level corroboration

## Status and scope

This document records a supplemental result from the PP-14E.6 full STRING protein-node audit. It does not rewrite the original PP-14E accession-history classifications and does not claim exact isoform identity.

The audit establishes a stronger result than the earlier cross-file check: each cohort UniProt accession is present as an exact `Ensembl_UniProt` alias on its corresponding STRING protein node, and at least one current Ensembl translation xref from the current UniProt record is also present among aliases of that same node.

## Pinned input

- File: `data/cache/string/12.5/9606.protein.aliases.txt.gz`
- SHA-256: `b65f730b993ed0c1bd72edf4565d3d425db42861101b29699704810e8f125680`
- Size: 19,777,800 bytes
- Header: `#string_protein_id, alias, source` (three columns)
- Rows read: 3,889,207
- Unique source values: 90
- Audit output: `data/reports/pp14e-string-protein-identity-audit.log` (user-collected PP-14E.6 terminal evidence)

## Exact cohort accession aliases

All seven cohort accessions were found exactly once, with source `Ensembl_UniProt`, on the expected STRING node:

| Cohort UniProt accession | STRING protein node | Alias source | Count |
|---|---|---|---:|
| `A0A024R0K5` | `9606.ENSP00000221992` | `Ensembl_UniProt` | 1 |
| `A0A024QZ33` | `9606.ENSP00000247026` | `Ensembl_UniProt` | 1 |
| `A0A024QZ42` | `9606.ENSP00000264933` | `Ensembl_UniProt` | 1 |
| `A0A024QZW4` | `9606.ENSP00000368981` | `Ensembl_UniProt` | 1 |
| `A0A024QZP7` | `9606.ENSP00000378699` | `Ensembl_UniProt` | 1 |
| `A0A024R214` | `9606.ENSP00000477715` | `Ensembl_UniProt` | 1 |
| `A0A024QZX5` | `9606.ENSP00000484343` | `Ensembl_UniProt` | 1 |

## Same-node corroboration from current UniProt Ensembl xrefs

The full node audit also found at least one current ENSP xref from each live UniProt record among aliases attached to that same STRING node:

| Cohort accession | Current UniProt ENSP found on same STRING node |
|---|---|
| `A0A024QZ33` | `ENSP00000477862` |
| `A0A024QZ42` | `ENSP00000485024` |
| `A0A024QZP7` | `ENSP00000397973` |
| `A0A024QZW4` | `ENSP00000498054` (one of 19 current ENSP xrefs) |
| `A0A024QZX5` | `ENSP00000481398`, `ENSP00000495362` |
| `A0A024R0K5` | `ENSP00000482303` |
| `A0A024R214` | `ENSP00000478598` |

For `A0A024R214`, the other current UniProt ENSP xref `ENSP00000488102` was not found in this alias-file audit. This does not negate the same-node corroboration through `ENSP00000478598`, but must remain visible as a partial rather than complete set match.

## Interpretation

The evidence supports a STRING **protein-node-level mapping** for all seven cohort accessions:

1. The exact cohort UniProt accession is explicitly attached to the expected STRING node through the `Ensembl_UniProt` alias source.
2. At least one current Ensembl translation cross-reference from the corresponding live UniProt record is also attached to that same node.

This reconciles the earlier observation that the canonical ENSP encoded in the STRING node identifier differs from current UniProt ENSP xrefs. STRING aliases are a multi-alias namespace for a protein node; the node identifier is not the only ENSP alias attached to that node.

### What this does not prove

- It does not prove that every ENSP alias on a STRING node is the same transcript or isoform.
- It does not establish exact amino-acid sequence identity between every alias translation.
- It does not establish the precise upstream snapshot/date used to generate STRING 12.5 aliases.
- It does not change the original PP-14E exact current/historical cross-reference classifications.
- It does not authorize changing `APPROVED_ENSEMBL_BY_ACCESSION`, loosening identity validation, or rerunning ingestion.

## Supplemental classification

Use `STRING_ALIAS_GROUP_CORROBORATED` as a **separate node-level evidence label**, not as a replacement for the original PP-14E pair classification.

Definition: the cohort UniProt accession is an exact `Ensembl_UniProt` alias on a STRING node, and at least one current Ensembl xref from the live UniProt record is also an alias on that same node.

This label means the STRING node association is corroborated. It must not be described as `EXACT_CURRENT_XREF` or `EXACT_HISTORICAL_XREF`, which require direct exact accession-to-ENSP cross-reference evidence.

## Policy recommendation

- Record all seven cohort accessions as node-level corroborated for downstream **evidence interpretation**.
- Preserve the existing strict accession-to-canonical-ENSP validator and its allowlist unchanged.
- Do not use this supplemental label to silently bypass the validator.
- If the project later needs to accept node-level alias-group corroboration in production, propose that as a separate policy/implementation task with explicit semantics, regression tests, and approval.
