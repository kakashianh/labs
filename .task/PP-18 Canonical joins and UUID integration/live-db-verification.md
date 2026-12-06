# PP-18 — Live PostgreSQL verification runbook

## Purpose

Verify the live Codespaces PostgreSQL state before implementing PP-18 canonical joins. This is a read-only audit. It does not create UUIDs, write rows, run migrations, or change schema.

The script uses the application's existing `PROTEIN3D_*` settings via `get_settings()`; do not copy credentials into commands or reports. It starts a PostgreSQL read-only transaction and introspects actual columns before issuing table-specific queries.

## Preconditions

- Run from the repository root in the existing Protein3D Codespace.
- Ensure the expected local PostgreSQL service is already running.
- Do not run `alembic upgrade`, ingestion commands, or any write operation as part of this verification.
- The report may contain internal UUIDs and source identifiers. Keep it in the repository's local `data/reports/` directory and do not commit it.

## One grouped terminal command

This runs Alembic's read-only revision inspection and then the read-only SQL audit. It creates one timestamped log under `data/reports/`, preserves the real exit status through `tee`, and does not use `/tmp`.

```bash
mkdir -p data/reports
LOG="data/reports/pp18-live-db-verification-$(date -u +%Y%m%dT%H%M%SZ).log"
set -o pipefail
{
  echo "===== PP-18 LIVE DATABASE VERIFICATION ====="
  echo "UTC: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo
  echo "===== ALEMBIC CURRENT (READ ONLY) ====="
  uv run alembic current
  ALEMBIC_STATUS=$?
  echo "ALEMBIC_EXIT_CODE=$ALEMBIC_STATUS"
  if [ "$ALEMBIC_STATUS" -ne 0 ]; then
    exit "$ALEMBIC_STATUS"
  fi
  echo
  echo "===== READ-ONLY POSTGRESQL AUDIT ====="
  uv run python - <<'PY'
from __future__ import annotations

import json
from sqlalchemy import inspect, text
from protein3d.config import get_settings
from protein3d.metadata.database import build_engine

EXPECTED_TABLES = (
    "proteins",
    "protein_id_mappings",
    "structures",
    "structure_protein_chains",
    "go_annotations",
    "dataset_runs",
    "artifacts",
)

engine = build_engine(get_settings())
try:
    with engine.connect() as connection:
        with connection.begin():
            # PostgreSQL rejects any accidental DML/DDL in this transaction.
            connection.exec_driver_sql("SET TRANSACTION READ ONLY")
            inspector = inspect(connection)
            available = set(inspector.get_table_names())
            print("DATABASE_READ_ONLY=true")
            print("DATABASE_NAME=" + str(connection.execute(text("SELECT current_database()")).scalar_one()))
            print("SERVER_VERSION=" + str(connection.execute(text("SHOW server_version")).scalar_one()))
            print("ALEMBIC_VERSION_ROWS=" + str(connection.execute(
                text("SELECT version_num FROM alembic_version ORDER BY version_num")
            ).scalars().all()))

            print("\n===== ACTUAL TABLE COLUMNS =====")
            for table in EXPECTED_TABLES:
                if table not in available:
                    print(f"MISSING_TABLE={table}")
                    continue
                columns = inspector.get_columns(table)
                print(f"TABLE={table}")
                print(json.dumps([
                    {"name": c["name"], "type": str(c["type"]), "nullable": c["nullable"]}
                    for c in columns
                ], sort_keys=True))

            print("\n===== TABLE ROW COUNTS =====")
            for table in EXPECTED_TABLES:
                if table in available:
                    count = connection.execute(text(f'SELECT count(*) FROM "{table}"')).scalar_one()
                    print(f"{table}={count}")

            required = {"proteins", "protein_id_mappings"}
            if required.issubset(available):
                print("\n===== CANONICAL PROTEINS =====")
                print("PROTEIN_COUNT=" + str(connection.execute(
                    text("SELECT count(*) FROM proteins")
                ).scalar_one()))
                if "organism_id" in {c["name"] for c in inspector.get_columns("proteins")}:
                    print("ORGANISM_ID_COUNTS=" + json.dumps([
                        dict(row._mapping) for row in connection.execute(text(
                            "SELECT organism_id, count(*) AS rows "
                            "FROM proteins GROUP BY organism_id ORDER BY organism_id NULLS FIRST"
                        ))
                    ], default=str))

                print("\n===== MAPPING COUNTS =====")
                print(json.dumps([
                    dict(row._mapping) for row in connection.execute(text(
                        "SELECT source, source_version, mapping_status, count(*) AS rows, "
                        "count(DISTINCT protein_id) AS distinct_proteins "
                        "FROM protein_id_mappings "
                        "GROUP BY source, source_version, mapping_status "
                        "ORDER BY source, source_version, mapping_status"
                    ))
                ], default=str))

                print("\n===== STRING MAPPING RECORDS =====")
                print(json.dumps([
                    dict(row._mapping) for row in connection.execute(text(
                        "SELECT m.mapping_id, m.protein_id, m.source, m.source_id, "
                        "m.source_version, m.mapping_status, m.canonical_accession, "
                        "p.organism_id, (p.protein_id IS NOT NULL) AS target_exists "
                        "FROM protein_id_mappings AS m "
                        "LEFT JOIN proteins AS p ON p.protein_id = m.protein_id "
                        "WHERE lower(m.source) = 'string' "
                        "ORDER BY m.source_version, m.source_id"
                    ))
                ], default=str))

                print("\n===== MAPPING TARGET CARDINALITY =====")
                print(json.dumps([
                    dict(row._mapping) for row in connection.execute(text(
                        "SELECT source, source_version, protein_id, count(*) AS mapping_rows, "
                        "count(DISTINCT source_id) AS distinct_source_ids "
                        "FROM protein_id_mappings WHERE protein_id IS NOT NULL "
                        "GROUP BY source, source_version, protein_id "
                        "HAVING count(*) > 1 ORDER BY source, source_version, protein_id"
                    ))
                ], default=str))

            if "structures" in available:
                print("\n===== STRUCTURE NULL-VERSION DUPLICATES =====")
                print(json.dumps([
                    dict(row._mapping) for row in connection.execute(text(
                        "SELECT source, source_structure_id, count(*) AS rows "
                        "FROM structures WHERE source_version IS NULL "
                        "GROUP BY source, source_structure_id HAVING count(*) > 1 "
                        "ORDER BY source, source_structure_id"
                    ))
                ], default=str))

            if "structure_protein_chains" in available:
                print("\n===== STRUCTURE CHAIN COUNTS =====")
                print(json.dumps([
                    dict(row._mapping) for row in connection.execute(text(
                        "SELECT count(*) AS associations, "
                        "count(DISTINCT structure_id) AS structures, "
                        "count(DISTINCT protein_id) AS proteins "
                        "FROM structure_protein_chains"
                    ))
                ], default=str))

            if "go_annotations" in available:
                print("\n===== GO NULLABLE NATURAL-KEY DUPLICATES =====")
                print(json.dumps([
                    dict(row._mapping) for row in connection.execute(text(
                        "SELECT protein_id, term_id, evidence_code, source_version, "
                        "reference, qualifier, count(*) AS rows "
                        "FROM go_annotations "
                        "WHERE reference IS NULL OR qualifier IS NULL "
                        "GROUP BY protein_id, term_id, evidence_code, source_version, "
                        "reference, qualifier HAVING count(*) > 1 "
                        "ORDER BY protein_id, term_id"
                    ))
                ], default=str))

            if "artifacts" in available and "dataset_runs" in available:
                print("\n===== RECENT DATASET RUNS =====")
                print(json.dumps([
                    dict(row._mapping) for row in connection.execute(text(
                        "SELECT dataset_run_id, dataset_name, dataset_type, source, "
                        "source_version, status, created_at "
                        "FROM dataset_runs ORDER BY created_at DESC LIMIT 30"
                    ))
                ], default=str))
                print("\n===== RECENT ARTIFACT METADATA =====")
                print(json.dumps([
                    dict(row._mapping) for row in connection.execute(text(
                        "SELECT artifact_id, dataset_run_id, job_id, uri, artifact_format, "
                        "size_bytes, checksum, checksum_algorithm, source_version, created_at "
                        "FROM artifacts ORDER BY created_at DESC LIMIT 50"
                    ))
                ], default=str))
finally:
    engine.dispose()
PY
  AUDIT_STATUS=$?
  echo "AUDIT_EXIT_CODE=$AUDIT_STATUS"
  exit "$AUDIT_STATUS"
} 2>&1 | tee "$LOG"
STATUS=${PIPESTATUS[0]}
echo "LOG_FILE=$LOG"
echo "COMMAND_EXIT_CODE=$STATUS"
exit "$STATUS"
```

## Interpretation checklist

1. Alembic revision should be `0002_pp15_go_annotations` or a later known migration. Stop if it is behind or unexpected; do not upgrade as part of this audit.
2. Confirm the expected tables and columns exist. Compare actual columns with `src/protein3d/metadata/models.py` and migrations.
3. Review `STRING MAPPING RECORDS`. For a row to be a candidate canonical association, its status must be permitted by the PP-14 policy, `protein_id` must be non-null, and `target_exists` must be true. Do not promote unresolved or ambiguous records.
4. Compare the live STRING mapping records to the exact 10-row PP-17 crosswalk in `data/processed/pp17-pr66-spark-integration-v2/string-crosswalk` if that output still exists. The expected historical split was 3 mapped / 7 unresolved; any difference requires investigation, not an automatic update.
5. Review target cardinality for multiple source identifiers resolving to one canonical UUID. This may be legitimate; inspect provenance and source policy before treating it as an error. Multiple conflicting UUID targets for one source identity must fail closed.
6. Review structure NULL-version duplicates and GO nullable natural-key duplicates. PostgreSQL unique constraints normally allow multiple NULLs unless configured otherwise.
7. Recent artifact metadata is only a database inventory. It does not prove the MinIO object exists or that a PP-16 manifest is valid; those require the manifest/object integrity checks already defined by PP-17.
8. Distinguish missing/unpublished artifacts from valid published empty datasets.

## Deliverable

Attach the generated `data/reports/pp18-live-db-verification-*.log` output in the conversation for analysis. Do not commit the log. The next step is to reconcile the observed live data with the PP-17 crosswalk and publish a bounded join design only after all UUID, status, and taxon checks pass.

## Safety boundary

This runbook only issues `SELECT`, schema introspection, and session-level `SET TRANSACTION READ ONLY`. It intentionally does not run ingestion, migrations, or DML/DDL.
