# PP-14E — Investigate STRING–UniProt historical cross-reference identity

## Status

- Type: evidence-only investigation
- Target branch: `project/Protein3D-PPI`
- Scope: the seven human UniProt accessions rejected by the exact STRING 12.5 identity policy
- Writes to application data: prohibited
- Implementation changes: out of scope

## Context

PP-14C established that all seven cohort accessions are current human UniProt primary accessions and have current Ensembl cross-references. The checksum-verified STRING 12.5 aliases artifact contains one `Ensembl_UniProt` alias for each accession, but each alias ENSP differs from the current Ensembl xrefs returned for the cohort accession.

PP-14D then queried Ensembl REST `lookup`, `archive`, and `xrefs` for all seven alias ENSP identifiers. All endpoint calls returned HTTP 200. All seven ENSP identifiers resolve as current human Translation objects in Ensembl release 116, with no replacement identifier. Each has a direct UniProt xref, but that xref identifies an accession other than the cohort accession.

This is a direct cross-reference disagreement. It does not, by itself, establish whether the cohort accession was historically a secondary accession, whether the STRING mapping was generated from a different historical UniProt/Ensembl snapshot, or whether the two identifiers refer to different proteins. PP-14D did not retrieve historical Ensembl release-specific xrefs or authoritative UniProt accession-history evidence.

### Exact cohort pairs

| Cohort UniProt accession | STRING 12.5 alias ENSP |
|---|---|
| `A0A024QZ33` | `ENSP00000247026` |
| `A0A024QZ42` | `ENSP00000264933` |
| `A0A024QZP7` | `ENSP00000378699` |
| `A0A024QZW4` | `ENSP00000368981` |
| `A0A024QZX5` | `ENSP00000484343` |
| `A0A024R0K5` | `ENSP00000221992` |
| `A0A024R214` | `ENSP00000477715` |

The source alias artifact recorded in PP-14B.4 has SHA-256:

`b65f730b993ed0c1bd72edf4565d3d425db42861101b29699704810e8f125680`

## Objective

Establish whether any exact accession-level historical relationship can be proven between each cohort UniProt accession and its corresponding STRING alias ENSP. In particular, investigate:

1. UniProt accession history, including secondary/merged accessions and any documented primary-accession transitions.
2. Whether the direct UniProt accession currently attached to each ENSP has a documented historical relationship to the cohort accession.
3. Ensembl release-specific cross-references for the alias ENSP, where authoritative historical data is available.
4. The source/version provenance of the STRING 12.5 aliases mapping, including whether the alias file was generated from a known UniProt or Ensembl snapshot.
5. Whether the combined evidence supports exact protein identity, a conflicting identity, or remains inconclusive.

## Investigation procedure

### 1. Reproduce and pin the inputs

- Read the seven pairs from the PP-14C/PP-14D reports.
- Verify the aliases artifact URI, SHA-256, size, and artifact metadata against the recorded PP-14B.4 run.
- Reuse the already collected PP-14C UniProt live responses and PP-14D Ensembl REST responses as baseline evidence.
- Do not replace, refresh, or rewrite the source artifact.

### 2. Investigate UniProt accession history

For each cohort accession and each direct UniProt accession returned by PP-14D:

- Query authoritative UniProt resources for accession history and secondary-accession relationships.
- Determine whether the cohort accession is listed as a secondary accession, merged accession, obsolete accession, or historical identifier of the direct xref accession.
- Capture primary/secondary accession fields, entry status, organism/taxon, sequence/version metadata, response status, endpoint URL, collection timestamp, and response hash.
- Distinguish an accession alias relationship from an exact sequence/protein identity claim. A shared gene, family, or annotation is not sufficient.
- If UniProt exposes no authoritative history for a pair, record the endpoint/result gap explicitly; do not infer a relationship.

### 3. Investigate historical Ensembl cross-references

- Identify authoritative Ensembl release-specific resources or archived cross-reference datasets suitable for checking each ENSP against the UniProt accession valid at the relevant release.
- Query only documented endpoints/resources. Record the exact Ensembl release, resource URL, retrieval timestamp, HTTP/status information, and raw response hash.
- Check whether any historical release directly links the alias ENSP to the exact cohort UniProt accession.
- Where the relevant release cannot be established from STRING provenance, do not select a release merely because it produces a match.
- A current ENSP lookup, current archive record, gene-level correspondence, or replacement identifier alone is not historical identity proof.

### 4. Establish STRING 12.5 alias provenance

- Inspect authoritative STRING 12.5 release documentation, download metadata, source code/documentation, or published data-generation notes for the aliases file.
- Determine whether the alias namespace `Ensembl_UniProt` is sourced from UniProt cross-references, Ensembl mappings, or another documented pipeline.
- Record the precise source version/date/release if published.
- If provenance is not public or cannot be established, record it as an unresolved evidence gap. Do not infer the mapping snapshot from the crawl date, current Ensembl release, or filename.

### 5. Classify each pair conservatively

Use exactly one classification per cohort pair:

- `EXACT_CURRENT_XREF`: authoritative current source directly links the exact cohort UniProt accession to the alias ENSP.
- `EXACT_HISTORICAL_XREF`: authoritative historical release/source directly links the exact cohort UniProt accession to the alias ENSP.
- `DOCUMENTED_ACCESSION_HISTORY`: authoritative UniProt accession history proves a primary/secondary/merged accession relationship, but the exact ENSP-to-cohort-accession historical link is not independently established.
- `CONFLICTING_XREF`: authoritative evidence directly assigns the ENSP to a different UniProt accession and no documented accession-history relationship reconciles the pair.
- `NO_ENOUGH_EVIDENCE`: available sources do not establish or reliably contradict exact identity.

A documented accession-history relationship must not automatically be treated as an exact ENSP mapping unless the protein-level relationship is independently established. Gene symbols, gene IDs, annotations, sequence similarity, and biological plausibility must not be used as substitutes for direct accession-level evidence.

## Deliverables

Write durable local reports under `data/reports/`:

- `pp14e-uniprot-accession-history.json`: raw UniProt history responses, statuses, endpoint URLs, timestamps, and hashes.
- `pp14e-ensembl-historical-xrefs.json`: raw historical Ensembl cross-reference responses and release metadata.
- `pp14e-string-alias-provenance.md`: source-backed STRING 12.5 alias-generation findings and unresolved gaps.
- `pp14e-identity-decision.md`: one row per pair with classification, supporting evidence references, and rationale.
- `pp14e-investigation.log`: grouped command output, failures, and final exit status.

Preserve raw responses. Record failures and unavailable endpoints explicitly. Reports must be reproducible and include UTC collection timestamps. Do not silently normalize away conflicting, missing, or versioned accession fields.

## Safety and non-goals

This task is read-only except for writing local evidence reports. It must not:

- modify application source code, tests, migrations, configuration, or dependency files;
- write to PostgreSQL, MinIO, caches, or checkpoints;
- run STRING crawl, UniProt resolution, GO ingestion, or any other ingestion command;
- modify `APPROVED_ENSEMBL_BY_ACCESSION` or any identity allowlist;
- loosen exact matching or introduce gene-symbol, alias-namespace, or sequence-similarity fallbacks;
- rewrite historical dataset runs, alter existing artifacts, or reassign protein UUIDs;
- treat a documented accession-history relation as automatic approval to change identity policy.

## Acceptance criteria

- All seven pairs are checked against authoritative UniProt accession-history evidence, with unavailable resources and failures recorded.
- Historical Ensembl cross-reference evidence is collected for relevant releases where a release can be grounded in authoritative STRING provenance; otherwise the release/provenance gap is explicit.
- STRING 12.5 alias provenance is supported by an authoritative source or explicitly marked unavailable.
- Each pair receives exactly one conservative classification with direct evidence references and rationale.
- The final report separates exact current/historical protein identity from accession-history relationships and unresolved evidence.
- The report states whether evidence is sufficient to prepare a separate policy-change proposal; no policy change is made by this task.
- No application data, ingestion state, or identity policy is modified.

## Next decision

Only pairs with `EXACT_CURRENT_XREF` or `EXACT_HISTORICAL_XREF` may be considered for a separate implementation proposal to change the identity allowlist. `DOCUMENTED_ACCESSION_HISTORY` alone is not sufficient. Any implementation proposal must include accession-specific evidence, explicit policy impact, regression tests, and separate approval before code changes or ingestion.
