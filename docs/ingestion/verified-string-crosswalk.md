# PP-14B.1 verified STRING crosswalk

The module `protein3d.ingestion.string_identity` provides a pure verifier for exact
STRING `Ensembl_UniProt` candidates. It accepts a candidate only when:

- the source token is exactly `Ensembl_UniProt`;
- the alias exactly equals the cohort UniProt accession;
- the candidate is human taxon 9606;
- the STRING protein stable ID matches an explicit UniProtKB Ensembl protein
  cross-reference for that same accession and taxon.

Only a terminal numeric Ensembl version suffix is ignored for stable-ID comparison.
The original candidate and evidence identifiers remain unchanged in the input
records. Gene symbols, Ensembl REST xrefs, STRING best-match results, and sequence
similarity are not accepted as independent evidence.

The reviewed snapshot is stored at
`data/evidence/pp14b1/verified-ensembl-crosswalk.json`. It records three GO
pairs and seven NO-GO accessions from the 2026-12-03 PP-14B evidence report.

**Important activation boundary:** this PR does not change
`iter_uniprot_aliases`, `build_crosswalk`, or `string_crawler`. The reviewed
snapshot is not wired into production ingestion. A subsequent change must
re-fetch current UniProtKB records, validate response schema and taxonomy,
persist response provenance/checksums, and fail the dataset run on technical
verification errors before enabling these aliases. Do not run STRING crawl based
on this snapshot alone.
