# UniProt Reference Proteome bootstrap (PP-12A)

## Purpose and identity rules

PP-12A seeds the PP-12 PostgreSQL protein registry from the UniProt Reference Proteome for Homo sapiens. The default proteome is \`UP000005640\` and the default NCBI taxonomy ID is \`9606\`.

- \`proteins.protein_id\` remains a project-generated UUIDv4.
- The UniProt primary accession is stored in \`protein_id_mappings\` with \`source='uniprot'\` and \`mapping_status='resolved'\`.
- \`proteins.canonical_accession\` is a convenience field, not the internal identity.
- Re-importing the same UniProt release reuses the same UUID and does not create duplicate protein or mapping rows.
- A newer release creates a versioned mapping row for the same protein UUID. Existing protein identity is not replaced.
- Only canonical primary accessions returned by UniProtKB search are imported. Isoform-style accessions (\`ACCESSION-2\`) are reported as rejected with \`isoform_accession_not_imported\`; the bootstrap does not fabricate independent isoform protein identities.
- Source records with a taxonomy other than the configured taxon, invalid accessions, or invalid sequences are reported in the JSONL manifest and are not inserted.

## Source contract

The implementation uses the official UniProt REST API:

- Base URL: \`https://rest.uniprot.org\`
- Endpoint: \`/uniprotkb/search\`
- Query: \`proteome:UP000005640\` (configurable)
- Format: JSON
- Requested fields: accession, protein name, gene names, organism ID, sequence length, and canonical sequence.
- Pagination: follow the API \`Link\` header (\`rel="next"\`) with a maximum page size of 500.
- Provenance: \`X-UniProt-Release\`, \`X-UniProt-Release-Date\`, retrieval timestamp, query, proteome, taxonomy, page count, counts, checksums, and artifact URIs.

The full proteome is not fetched by default. The CLI defaults to a safe sample limit of 10. Full import requires an explicit \`--all\`.

Official references:
- [UniProt REST API documentation](https://www.uniprot.org/api-documentation)
- [UniProt API query and pagination guide](https://www.uniprot.org/help/api_queries)
- [What are proteomes?](https://www.uniprot.org/help/proteome)

## Configuration

Environment variables use the \`PROTEIN3D_\` prefix:

| Variable | Default | Purpose |
|---|---|---|
| \`PROTEIN3D_UNIPROT_API_BASE_URL\` | \`https://rest.uniprot.org\` | UniProt API base |
| \`PROTEIN3D_UNIPROT_PROTEOME_ACCESSION\` | \`UP000005640\` | Human reference proteome |
| \`PROTEIN3D_UNIPROT_TAXONOMY_ID\` | \`9606\` | Expected NCBI taxonomy ID |
| \`PROTEIN3D_UNIPROT_SAMPLE_LIMIT\` | \`10\` | Safe default import limit |
| \`PROTEIN3D_UNIPROT_PAGE_SIZE\` | \`500\` | API page size (maximum 500) |
| \`PROTEIN3D_EXTERNAL_REQUEST_TIMEOUT_SECONDS\` | \`20\` | Request timeout shared with other external clients |
| \`PROTEIN3D_EXTERNAL_MAX_RETRIES\` | \`3\` | Bounded retry count |

PostgreSQL and MinIO use the existing PP-12 \`PROTEIN3D_DATABASE_*\` and \`PROTEIN3D_OBJECT_STORAGE_*\` settings. The bootstrap creates the configured bucket if absent, stores raw API pages and a per-run JSONL manifest in MinIO, verifies object size and SHA-256 by readback, and writes artifact metadata to the existing \`artifacts\` table.

## Run commands

Apply the existing PP-12 migrations and start PP-11 PostgreSQL/MinIO first:

\`\`\`bash
uv run --locked alembic upgrade head

# Safe first run: at most 10 records
uv run --locked protein3d uniprot-bootstrap \\
  --sample-limit 10 \\
  --manifest data/manifests/uniprot-human-sample.jsonl

# Import the full configured reference proteome (explicit opt-in)
uv run --locked protein3d uniprot-bootstrap --all

# Optional overrides
uv run --locked protein3d uniprot-bootstrap \\
  --proteome UP000005640 \\
  --taxonomy-id 9606 \\
  --sample-limit 100
\`\`\`

The command creates a \`dataset_runs\` row (\`uniprot_reference_proteome\`) and a linked \`jobs\` row. Page writes are committed in bounded transactions. If a later page fails, the dataset run is marked failed, committed pages remain safe to re-run, and the partial JSONL manifest is retained in MinIO as `manifest.partial.jsonl` when storage is available. The next run reuses existing identities and mappings.

## Output and validation

Raw source page objects and manifests are stored under:

\`\`\`text
s3://{bucket}/{prefix}/raw/uniprot_reference_proteome/{proteome}/{release}/page-00001.json
s3://{bucket}/{prefix}/raw/uniprot_reference_proteome/{proteome}/runs/{dataset_run_id}/manifest.jsonl
\`\`\`

Each manifest row includes the external accession, internal UUID (when resolved), taxonomy, import outcome, and rejection reason when applicable. The dataset run records source release/date, counts, parameters, manifest URI, and checksum.

Verify the registry:

\`\`\`sql
SELECT p.organism_id, m.source, m.mapping_status, COUNT(*)
FROM proteins AS p
JOIN protein_id_mappings AS m ON m.protein_id = p.protein_id
WHERE p.organism_id = '9606'
  AND m.source = 'uniprot'
  AND m.mapping_status = 'resolved'
GROUP BY p.organism_id, m.source, m.mapping_status;

SELECT dataset_name, status, source_version, provenance
FROM dataset_runs
WHERE dataset_name = 'uniprot_reference_proteome'
ORDER BY created_at DESC;
\`\`\`

Do not run PP-13 until this readiness query returns at least one row. PP-13 now fails its preflight with an actionable message when the eligible cohort is empty.

## Operational boundaries

- PP-12A does not change the schema or run migrations.
- It does not crawl AlphaFold/STRING, collect GO annotations, or create Parquet datasets.
- It does not delete records missing from a later UniProt release. Removal/reconciliation requires a separately approved policy.
- A successful CI run validates fixtures and PostgreSQL behavior; it does not prove that the user's private Compose database or MinIO service is reachable. Run the bounded live sample from the user's environment before full-proteome import.
