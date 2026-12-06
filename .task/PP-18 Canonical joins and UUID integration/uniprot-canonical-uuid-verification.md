# PP-18 — UniProt to canonical UUID verification runbook

## Purpose

Verify the exact live PostgreSQL bridge from UniProt accessions to existing canonical protein UUIDs before PP-18 implements any canonical join. This is a read-only follow-up to the initial PP-18 live database audit.

The previous audit established 10 canonical proteins, all with organism_id `9606`, 10 resolved `uniprot` mappings and 10 resolved `uniprot_secondary` mappings. It found no STRING mapping rows. This runbook determines whether the primary UniProt mapping rows are one-to-one, point to the expected canonical protein, and agree across:

- `proteins.canonical_accession`
- `protein_id_mappings.source_id`
- `protein_id_mappings.canonical_accession`
- `protein_id_mappings.protein_id` → `proteins.protein_id`

It does not create STRING mappings or modify any database state.

## Preconditions and safety

- Run from the repository root in the existing Protein3D Codespace.
- Ensure the existing local PostgreSQL service is running.
- Do not run migrations, ingestion, INSERT, UPDATE, DELETE, or DDL.
- Do not paste database credentials into the command.
- The report contains internal UUIDs and accessions. Keep it under `data/reports/` and do not commit it.
- The SQL transaction is explicitly read-only.

## One grouped terminal command

The command captures output in a timestamped report under `data/reports/`, preserves the actual command exit code through `tee`, and does not use `/tmp`.

```bash
mkdir -p data/reports
LOG="data/reports/pp18-uniprot-canonical-uuid-$(date -u +%Y%m%dT%H%M%SZ).log"
set -o pipefail
{
  echo "===== PP-18 UNIPROT → CANONICAL UUID VERIFICATION ====="
  echo "UTC: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo
  echo "===== READ-ONLY POSTGRESQL CHECK ====="
  uv run python - <<'PY'
from __future__ import annotations

import json
from sqlalchemy import text
from protein3d.config import get_settings
from protein3d.metadata.database import build_engine

engine = build_engine(get_settings())

def emit_rows(connection, label: str, statement: str) -> list[dict[str, object]]:
    rows = [dict(row._mapping) for row in connection.execute(text(statement))]
    print(f"\n===== {label} =====")
    print(json.dumps(rows, default=str, sort_keys=True))
    return rows

try:
    with engine.connect() as connection:
        with connection.begin():
            connection.exec_driver_sql("SET TRANSACTION READ ONLY")
            print("DATABASE_READ_ONLY=true")
            print("DATABASE_NAME=" + str(connection.execute(
                text("SELECT current_database()")
            ).scalar_one()))
            print("ALEMBIC_VERSION=" + str(connection.execute(
                text("SELECT version_num FROM alembic_version ORDER BY version_num DESC LIMIT 1")
            ).scalar_one()))

            # Exact rows, including the two accession fields and both UUID values.
            primary = emit_rows(
                connection,
                "PRIMARY UNIPROT MAPPING DETAIL",
                """
                SELECT
                    m.mapping_id,
                    m.source_id AS mapping_source_id,
                    m.source_version,
                    m.mapping_status,
                    m.protein_id AS mapping_protein_id,
                    m.canonical_accession AS mapping_canonical_accession,
                    p.protein_id AS joined_protein_id,
                    p.canonical_accession AS protein_canonical_accession,
                    p.organism_id,
                    (p.protein_id IS NOT NULL) AS target_exists,
                    (m.protein_id = p.protein_id) AS uuid_matches_join,
                    (m.source_id = p.canonical_accession) AS source_id_matches_protein_accession,
                    (m.source_id = m.canonical_accession) AS source_id_matches_mapping_accession,
                    (m.canonical_accession = p.canonical_accession) AS mapping_accession_matches_protein
                FROM protein_id_mappings AS m
                LEFT JOIN proteins AS p ON p.protein_id = m.protein_id
                WHERE lower(m.source) = 'uniprot'
                ORDER BY m.source_version, m.source_id
                """,
            )

            emit_rows(
                connection,
                "UNIPROT MAPPING STATUS AND CARDINALITY",
                """
                SELECT
                    source_version,
                    mapping_status,
                    count(*) AS mapping_rows,
                    count(DISTINCT source_id) AS distinct_source_ids,
                    count(DISTINCT protein_id) AS distinct_target_uuids,
                    count(*) FILTER (WHERE protein_id IS NULL) AS null_target_rows
                FROM protein_id_mappings
                WHERE lower(source) = 'uniprot'
                GROUP BY source_version, mapping_status
                ORDER BY source_version, mapping_status
                """,
            )

            emit_rows(
                connection,
                "DUPLICATE UNIPROT SOURCE IDENTITIES",
                """
                SELECT source_version, source_id, count(*) AS rows,
                       count(DISTINCT protein_id) AS distinct_target_uuids
                FROM protein_id_mappings
                WHERE lower(source) = 'uniprot'
                GROUP BY source_version, source_id
                HAVING count(*) > 1
                ORDER BY source_version, source_id
                """,
            )

            emit_rows(
                connection,
                "DUPLICATE CANONICAL ACCESSIONS",
                """
                SELECT canonical_accession, count(*) AS proteins,
                       count(DISTINCT protein_id) AS distinct_uuids
                FROM proteins
                WHERE canonical_accession IS NOT NULL
                GROUP BY canonical_accession
                HAVING count(*) > 1
                ORDER BY canonical_accession
                """,
            )

            emit_rows(
                connection,
                "NULL CANONICAL ACCESSIONS",
                """
                SELECT count(*) AS proteins_with_null_canonical_accession
                FROM proteins
                WHERE canonical_accession IS NULL
                """,
            )

            emit_rows(
                connection,
                "UNIPROT MAPPINGS WITH ACCESSION OR TARGET MISMATCH",
                """
                SELECT
                    m.source_id,
                    m.source_version,
                    m.mapping_status,
                    m.protein_id,
                    m.canonical_accession AS mapping_canonical_accession,
                    p.canonical_accession AS protein_canonical_accession,
                    p.organism_id
                FROM protein_id_mappings AS m
                LEFT JOIN proteins AS p ON p.protein_id = m.protein_id
                WHERE lower(m.source) = 'uniprot'
                  AND (
                    m.mapping_status <> 'resolved'
                    OR m.protein_id IS NULL
                    OR p.protein_id IS NULL
                    OR p.organism_id <> '9606'
                    OR m.source_id <> p.canonical_accession
                    OR (
                      m.canonical_accession IS NOT NULL
                      AND m.canonical_accession <> p.canonical_accession
                    )
                  )
                ORDER BY m.source_version, m.source_id
                """,
            )

            emit_rows(
                connection,
                "CANONICAL PROTEINS AND PRIMARY UNIPROT MAPPING COVERAGE",
                """
                SELECT
                    p.protein_id,
                    p.canonical_accession,
                    p.organism_id,
                    count(m.mapping_id) AS primary_uniprot_mapping_rows,
                    count(DISTINCT m.source_id) AS distinct_uniprot_source_ids,
                    count(*) FILTER (
                      WHERE m.mapping_status = 'resolved'
                        AND m.protein_id = p.protein_id
                        AND m.source_id = p.canonical_accession
                    ) AS exact_resolved_matches
                FROM proteins AS p
                LEFT JOIN protein_id_mappings AS m
                  ON m.protein_id = p.protein_id
                 AND lower(m.source) = 'uniprot'
                GROUP BY p.protein_id, p.canonical_accession, p.organism_id
                ORDER BY p.canonical_accession NULLS FIRST
                """,
            )

            emit_rows(
                connection,
                "SECONDARY UNIPROT MAPPING SUMMARY (SEPARATE NAMESPACE)",
                """
                SELECT
                    source_version,
                    mapping_status,
                    count(*) AS rows,
                    count(DISTINCT source_id) AS distinct_source_ids,
                    count(DISTINCT protein_id) AS distinct_target_uuids
                FROM protein_id_mappings
                WHERE lower(source) = 'uniprot_secondary'
                GROUP BY source_version, mapping_status
                ORDER BY source_version, mapping_status
                """,
            )

            # Summary booleans are deliberately diagnostic; they do not write or
            # promote any mapping. A failed predicate means stop and investigate.
            checks = {
                "all_primary_uniprot_rows_resolved_and_targeted": """
                    SELECT count(*) = 10 AND bool_and(
                      mapping_status = 'resolved' AND protein_id IS NOT NULL
                    )
                    FROM protein_id_mappings WHERE lower(source) = 'uniprot'
                """,
                "all_primary_targets_exist_and_are_human": """
                    SELECT count(*) = 10 AND bool_and(
                      p.protein_id IS NOT NULL AND p.organism_id = '9606'
                    )
                    FROM protein_id_mappings m
                    LEFT JOIN proteins p ON p.protein_id = m.protein_id
                    WHERE lower(m.source) = 'uniprot'
                """,
                "all_primary_source_ids_equal_canonical_accessions": """
                    SELECT count(*) = 10 AND bool_and(
                      m.source_id = p.canonical_accession
                      AND (m.canonical_accession IS NULL
                           OR m.canonical_accession = p.canonical_accession)
                    )
                    FROM protein_id_mappings m
                    JOIN proteins p ON p.protein_id = m.protein_id
                    WHERE lower(m.source) = 'uniprot'
                """,
                "primary_uniprot_source_ids_are_unique": """
                    SELECT count(*) = count(DISTINCT source_id)
                    FROM protein_id_mappings WHERE lower(source) = 'uniprot'
                """,
                "canonical_accessions_are_unique_and_non_null_for_cohort": """
                    SELECT count(*) = 10
                       AND count(canonical_accession) = 10
                       AND count(DISTINCT canonical_accession) = 10
                    FROM proteins WHERE organism_id = '9606'
                """,
            }
            print("\n===== VERIFICATION CHECKS =====")
            results = {}
            for name, sql in checks.items():
                results[name] = bool(connection.execute(text(sql)).scalar_one())
            print(json.dumps(results, indent=2, sort_keys=True))
            print("ALL_CHECKS_PASSED=" + str(all(results.values())).lower())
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

## Interpretation and stop conditions

1. Confirm exactly 10 primary `uniprot` mapping rows are present for the expected cohort. The script's count checks are intentionally bounded to 10 because the current PP-18 sample cohort is 10 human proteins.
2. Every primary mapping must have `mapping_status='resolved'`, a non-null `protein_id`, and a target row in `proteins`.
3. Every target protein must have `organism_id='9606'`.
4. `source_id` must exactly equal `proteins.canonical_accession`. If the mapping-level `canonical_accession` is populated, it must also exactly match. No case folding, gene-symbol matching, fuzzy matching, or sequence fallback is allowed.
5. Primary UniProt source IDs and cohort canonical accessions must be unique. Duplicate or missing accessions block implementation until explained.
6. `uniprot_secondary` is reported separately. Do not mix it into the primary UniProt identity join or treat it as a substitute for a failed primary mapping.
7. These checks establish the live UniProt → canonical UUID bridge only. They do not establish that the three STRING crosswalk rows have been persisted as STRING mappings, and they do not authorize inserting them.
8. Compare the output's 10 canonical accessions with the PP-17 crosswalk's 10 UniProt accessions. For the three PP-17 mapped rows, record the exact canonical UUID reached through this verified primary mapping. Keep the seven unresolved STRING rows unresolved.
9. If any check is false, stop. Do not create mappings, UUIDs, or database records as a workaround. Report the failing rows and update the join design to represent the unresolved/conflicting cases.

## Deliverable

Paste the generated `data/reports/pp18-uniprot-canonical-uuid-*.log` in the conversation. Do not commit the log. If all checks pass, the next PP-18 step is a bounded design for deterministic canonical association staging, still without database writes.

## Safety boundary

This runbook performs only schema-independent `SELECT` statements and session-level `SET TRANSACTION READ ONLY`. It performs no INSERT, UPDATE, DELETE, DDL, migration, ingestion, UUID generation, or artifact publication.
