# PP-14E supplemental identity decision — node-level result

## Executive decision

**All seven cohort accessions have STRING node-level alias corroboration.** This is stronger than an unsupported guess based on gene names or sequence similarity: the exact cohort UniProt accession appears in the checksum-pinned STRING 12.5 aliases file as an `Ensembl_UniProt` alias on its corresponding STRING protein node, and at least one current ENSP xref from the live UniProt record appears as another alias on that same node.

This result does **not** prove exact transcript/isoform identity and does **not** satisfy the original PP-14E definitions of `EXACT_CURRENT_XREF` or `EXACT_HISTORICAL_XREF`.

## Per-accession decision

| Cohort accession | Canonical STRING node ENSP | Exact cohort alias on node | Current UniProt ENSP alias also on node | Supplemental result |
|---|---|---:|---|---|
| `A0A024QZ33` | `ENSP00000247026` | Yes, 1 row | `ENSP00000477862` | `STRING_ALIAS_GROUP_CORROBORATED` |
| `A0A024QZ42` | `ENSP00000264933` | Yes, 1 row | `ENSP00000485024` | `STRING_ALIAS_GROUP_CORROBORATED` |
| `A0A024QZP7` | `ENSP00000378699` | Yes, 1 row | `ENSP00000397973` | `STRING_ALIAS_GROUP_CORROBORATED` |
| `A0A024QZW4` | `ENSP00000368981` | Yes, 1 row | `ENSP00000498054` (among 19 current xrefs) | `STRING_ALIAS_GROUP_CORROBORATED` |
| `A0A024QZX5` | `ENSP00000484343` | Yes, 1 row | `ENSP00000481398`, `ENSP00000495362` | `STRING_ALIAS_GROUP_CORROBORATED` |
| `A0A024R0K5` | `ENSP00000221992` | Yes, 1 row | `ENSP00000482303` | `STRING_ALIAS_GROUP_CORROBORATED` |
| `A0A024R214` | `ENSP00000477715` | Yes, 1 row | `ENSP00000478598`; `ENSP00000488102` not observed | `STRING_ALIAS_GROUP_CORROBORATED` (partial xref-set overlap) |

## Evidence chain

1. PP-14B.4 pinned the STRING 12.5 aliases artifact with SHA-256 `b65f730b993ed0c1bd72edf4565d3d425db42861101b29699704810e8f125680`.
2. PP-14E.6 parsed the actual three-column schema: `#string_protein_id`, `alias`, `source`.
3. The full audit read 3,889,207 rows and found each of the seven exact cohort accessions once with source `Ensembl_UniProt` on the corresponding STRING node.
4. The same node audit found at least one current UniProt ENSP cross-reference in the alias set of each corresponding node.
5. The PP-14E historical UniProt investigation independently completed all 564 requested UniSave version responses (HTTP 200), but exact semicolon-delimited `DR Ensembl` matches to the seven canonical STRING ENSP IDs remained 0/7. Five pairs had substring-only text matches; two had no historical ENSP substring evidence. These results remain unchanged and are not upgraded to exact historical xrefs by the node-level finding.

## Original PP-14E classifications versus supplemental result

The original PP-14E taxonomy asks an accession-to-ENSP question. The new evidence answers a different question: whether the cohort accession and a current UniProt ENSP alias are grouped under the same STRING protein node.

Therefore:
- Keep the original per-pair PP-14E classification separate and unchanged until the original evidence criteria are applied to all sources.
- Add the supplemental label `STRING_ALIAS_GROUP_CORROBORATED` for all seven node mappings.
- Do not relabel these as exact current/historical xrefs.
- Do not infer isoform equivalence from shared node membership.

## Operational impact

**No production policy change in this PR.**

- No allowlist changes.
- No code, tests, migrations, or configuration changes.
- No database or MinIO writes.
- No cache/checkpoint changes.
- No crawl, resolver, GO ingestion, or re-ingestion.
- Existing strict validator remains in force.

A future implementation proposal may consider a separately named node-level acceptance policy, but it must specify the semantics and prove that it cannot conflate STRING node membership with exact transcript/isoform identity. It requires its own approval and regression tests.

## Supporting local evidence

- `data/reports/pp14e-uniprot-accession-history.json`
- `data/reports/pp14e-ensembl-historical-xrefs.json`
- `data/reports/pp14e-string-alias-crosscheck.json`
- `data/reports/pp14e-alias-provenance-audit-v2.log`
- `data/reports/pp14e-string-protein-identity-audit.log` (PP-14E.6 full node audit)

The raw terminal audit was supplied in the conversation and is the source for the PP-14E.6 row-level findings. These local evidence files are not added to the repository by this documentation-only PR.
