# labs

Repository workspace for the user's software and research projects.

## Project tracks

- **3D-map-medical** — 3D urban GIS with spatial epidemic simulation.
- **Protein3D-PPI** — protein 3D structure and protein-protein interaction analysis.

## Protein3D-PPI

A reproducible Python workspace for protein 3D structure and protein-protein interaction (PPI) analysis. The initial repository setup is intentionally minimal; domain modules and scientific dependencies are introduced by their owning project tasks.

### Development environment

#### Supported Python version

The project currently targets **CPython 3.13.x** (`>=3.13,<3.14`). This baseline was selected against the planned scientific stack:

- PyTorch 2.15 supports Python 3.11–3.15.
- Current PySpark 4.3 documentation requires Python 3.11 or newer.
- Biopython 1.88 supports Python 3.10–3.14 (and has tested the 3.15 release candidate).

Python 3.13 is within the documented support ranges of these key libraries, while retaining a longer maintenance window than Python 3.11. Re-check compatibility when selecting exact dependency versions in the relevant pipeline/ML tasks.

#### Prerequisites

- CPython 3.13
- [uv](https://docs.astral.sh/uv/)
- GNU Make (optional; commands can be run directly)

#### First-time setup

```bash
uv lock
uv sync --locked
```

The `uv.lock` file records the resolved dependency graph. Whenever a task changes declared dependencies, run `uv lock` and commit the refreshed lockfile before relying on `uv sync --locked`.

#### Common commands

```bash
make setup
make lint
make format-check
make type-check
make test
make smoke
make check
```

The quality tools are invoked at explicit versions by the Makefile and CI. Unit tests are isolated from infrastructure-dependent integration tests using pytest markers. Integration tests can be expanded by PP-10 and subsequent infrastructure/pipeline tasks.

#### Run the CLI

```bash
uv run --locked protein3d --help
uv run --locked protein3d --version
```

#### Configuration and secrets

Copy `.env.example` to `.env` for local-only settings. Never commit `.env`, credentials, access tokens, or private connection strings. PP-12 owns the canonical typed application settings and PP-11/PP-12 will add infrastructure-specific variables as needed.

#### Data and model artifacts

Do not commit downloaded protein structures, large source datasets, model weights, embeddings, or generated pipeline outputs. Keep small synthetic test fixtures in version control; use the storage locations and lifecycle conventions defined by downstream tasks for larger artifacts.


### Local infrastructure (PP-11)

Docker Compose provides PostgreSQL and MinIO by default. Start optional graph and vector services only when needed:

```bash
cp .env.example .env
make infra-up
make infra-up-graph   # optional JanusGraph + Cassandra + Elasticsearch
make infra-up-vector  # optional Milvus + etcd
make infra-status
make infra-down
```

See [Local infrastructure guide](docs/infrastructure/docker-compose.md) for service profiles, ports, readiness checks, data persistence, troubleshooting, and the explicitly destructive `make infra-reset` command. Never commit the local `.env` file or its credentials.

### Project layout

```text
.
├── .github/workflows/ci.yml
├── configs/
├── data/
├── docs/
├── scripts/
├── src/protein3d/
├── tests/
│   ├── integration/
│   └── unit/
├── .env.example
├── .python-version
├── Makefile
├── pyproject.toml
└── uv.lock
```

### Compatibility references

- [Python version status](https://devguide.python.org/versions/)
- [PyTorch release compatibility matrix](https://github.com/pytorch/pytorch/blob/main/RELEASE.md)
- [PySpark installation and supported Python versions](https://spark.apache.org/docs/latest/api/python/getting_started/install.html)
- [Biopython release notes](https://github.com/biopython/biopython/blob/master/NEWS.rst)

### Metadata database (PP-12)

PP-12 introduces SQLAlchemy 2.x metadata models and Alembic migrations for proteins, external identifier mappings, structures/chains, dataset runs, jobs, and artifact references. PostgreSQL stores metadata only; large files remain in MinIO/S3-compatible object storage.

```bash
cp .env.example .env
uv lock
uv sync --locked
uv run alembic upgrade head
uv run pytest -m unit
uv run pytest -m integration  # requires Docker / Testcontainers
```

See [metadata schema and identity contracts](docs/architecture/metadata-schema.md). The protein_id is an opaque project-owned UUID; UniProt accessions and other external identifiers are tracked separately in protein_id_mappings.

-- NOTE:
PROTEIN3D_OBJECT_STORAGE_SECRET_KEY=protein3d_minio_local_only \
uv run --locked protein3d alphafold-crawl \
  --sample-limit 10 \
  --manifest data/manifests/alphafold-live-sample.jsonl
--

### UniProt cohort bootstrap (PP-12A)

Bootstrap the human reference-proteome cohort into the existing PP-12 metadata registry before running the AlphaFold crawler:

```bash
# Safe bounded sample (default limit is 10)
uv run --locked protein3d uniprot-bootstrap --sample-limit 10

# Full configured reference proteome requires explicit opt-in
uv run --locked protein3d uniprot-bootstrap --all
```

See [UniProt bootstrap operations](docs/ingestion/uniprot-bootstrap.md) for configuration, provenance, validation queries, and resume behavior. PP-13 requires at least one resolved human UniProt mapping and fails preflight when the cohort is empty.

### UniProt accession lifecycle resolution and GO annotations (PP-15)

After bootstrapping the original cohort, resolve secondary accessions against the official UniProt ID Mapping service before STRING ingestion:

```bash
# Bounded sample first; omit --sample-limit to resolve the full cohort
uv run --locked protein3d uniprot-resolve --sample-limit 10

# Retrieve molecular function, biological process, and cellular component GO annotations
uv run --locked protein3d uniprot-go --sample-limit 10
```

PP-15 preserves the original cohort accession and `protein_id` UUID. Verified canonical accessions are stored as versioned observations in the existing `protein_id_mappings` table and are used by PP-14 for exact STRING `UniProt_AC` matching. Ambiguous, many-to-one, taxonomy-mismatched, and unresolved accessions are not automatically promoted. GO evidence codes and source properties are retained in `go_annotations`.

Apply the PP-15 schema migration with `uv run alembic upgrade head`. Review resolver counts and reconcile each cohort member before rerunning `string-crawl`; a successful command alone does not constitute PP-14 live acceptance.


### mmCIF parsing and verified chain associations (PP-21)

After the AlphaFold crawler has stored mmCIF artifacts, parse and validate a bounded sample:

```bash
uv run --locked protein3d structure-parse \
  --manifest data/manifests/alphafold-live-sample.jsonl \
  --limit 10 --output-dir data/processed/structures
```

Only sequence-validated chain mappings are persisted in `structure_protein_chains`; metadata-only backfills are treated as provisional until revalidated. See [PP-21 parser contract](docs/structures/mmcif-parser.md) for residue numbering, sequence thresholds, provenance, and limitations.
