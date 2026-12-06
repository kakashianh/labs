# PP-18 — Read-only primary UniProt mapping snapshot export

## 1. Purpose

Create a deterministic, versioned local snapshot of the primary `uniprot` rows needed by PP-18 canonical association staging. The snapshot is exported from PostgreSQL using one read-only, repeatable-read transaction and is consumed as an explicit file input by the later Spark transformation.

This closes a provenance gap identified by PR #71: Spark must not query a mutable live database directly, and the repository currently has no manifest-backed PP-16 artifact for the primary UniProt mapping rows.

## 2. Repository facts

Verified from the current repository:

- `ProteinIdMapping` is defined in `src/protein3d/metadata/models.py`.
- Relevant fields are `source`, `source_id`, `source_version`, `mapping_status`, `protein_id`, `mapping_evidence`, and nullable mapping-level `canonical_accession`.
- Canonical protein fields needed for validation are `proteins.protein_id`, `canonical_accession`, and `organism_id`.
- The database helpers are in `src/protein3d/metadata/database.py`; `session_scope` commits on exit and is therefore intentionally not used for this read-only export.
- PP-16 `publish_validated_batch` registers metadata in PostgreSQL, so it is intentionally not used here. This export must not create ingestion runs, jobs, or artifact rows.

## 3. Snapshot contract

### 3.1 Scope

Export only rows where:

- `lower(source) = 'uniprot'`
- `source_version = '2026_04'`

Use a LEFT JOIN to `proteins` so missing canonical targets remain visible in the snapshot and can be rejected by the later reconciliation step. Do not filter by `mapping_status`; preserve every status for auditability.

### 3.2 Row schema

Each canonical JSONL record contains:

- `source`
- `source_version`
- `source_id`
- `mapping_status`
- `protein_id` (string UUID or null)
- `mapping_evidence` (string or null)
- `mapping_canonical_accession` (nullable field on the mapping row)
- `protein_canonical_accession` (nullable field from the joined protein)
- `organism_id` (nullable field from the joined protein)

The export is sorted by `source_id`, then `source`, then `source_version`. It uses sorted JSON keys, compact separators, UTF-8, and one trailing newline per row. Database-generated mapping UUIDs and timestamps are deliberately excluded so the snapshot represents the mapping contract rather than mutable row metadata.

### 3.3 Snapshot manifest

A companion local JSON manifest records:

- contract/schema version;
- database name (never credentials or connection URL);
- Alembic revision observed in the same transaction;
- source and source version;
- query contract identifier;
- transaction isolation/read-only mode;
- row count;
- JSONL SHA-256 and byte size;
- export timestamp (manifest metadata only).

The JSONL content checksum is the stable snapshot identity. The timestamp does not participate in the JSONL checksum.

## 4. Read-only Codespaces command

Run from the repository root. It writes only to `data/cache/pp18/` and saves the terminal log under `data/reports/`. It does not modify PostgreSQL, MinIO, migrations, or tracked source files.

```bash
mkdir -p data/cache/pp18 data/reports
set -o pipefail
LOG="data/reports/pp18-primary-uniprot-snapshot-export.log"

uv run --locked python - <<'PY' 2>&1 | tee "$LOG"
from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import text

from protein3d.config import get_settings
from protein3d.metadata.database import build_engine

SOURCE = "uniprot"
SOURCE_VERSION = "2026_04"
SCHEMA_VERSION = "pp18-primary-uniprot-mapping-snapshot-1.0"
QUERY_CONTRACT = "primary_uniprot_mapping_to_canonical_protein_v1"

output_dir = Path("data/cache/pp18")
output_dir.mkdir(parents=True, exist_ok=True)
snapshot_path = output_dir / "primary-uniprot-mappings.jsonl"
manifest_path = output_dir / "primary-uniprot-mappings.manifest.json"

engine = build_engine(get_settings())
try:
    with engine.connect() as connection:
        with connection.begin():
            connection.exec_driver_sql(
                "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"
            )
            database_name = connection.execute(
                text("SELECT current_database()")
            ).scalar_one()
            alembic_revision = connection.execute(
                text("SELECT version_num FROM alembic_version")
            ).scalar_one()
            rows = connection.execute(
                text(
                    """
                    SELECT
                        mapping.source,
                        mapping.source_version,
                        mapping.source_id,
                        mapping.mapping_status,
                        mapping.protein_id::text AS protein_id,
                        mapping.mapping_evidence,
                        mapping.canonical_accession AS mapping_canonical_accession,
                        protein.canonical_accession AS protein_canonical_accession,
                        protein.organism_id
                    FROM protein_id_mappings AS mapping
                    LEFT JOIN proteins AS protein
                        ON protein.protein_id = mapping.protein_id
                    WHERE lower(mapping.source) = :source
                      AND mapping.source_version = :source_version
                    ORDER BY mapping.source_id, mapping.source, mapping.source_version
                    """
                ),
                {"source": SOURCE, "source_version": SOURCE_VERSION},
            ).mappings().all()

            records = [dict(row) for row in rows]
            canonical_lines = [
                json.dumps(
                    record,
                    sort_keys=True,
                    separators=(",", ":"),
                    ensure_ascii=False,
                    allow_nan=False,
                )
                for record in records
            ]
            payload = (
                ("\n".join(canonical_lines) + "\n") if canonical_lines else ""
            ).encode("utf-8")
            checksum = hashlib.sha256(payload).hexdigest()

            temporary_path = snapshot_path.with_suffix(".jsonl.tmp")
            temporary_path.write_bytes(payload)
            temporary_path.replace(snapshot_path)

            manifest = {
                "schema_version": SCHEMA_VERSION,
                "query_contract": QUERY_CONTRACT,
                "database_name": database_name,
                "alembic_revision": alembic_revision,
                "source": SOURCE,
                "source_version": SOURCE_VERSION,
                "transaction_isolation": "REPEATABLE READ",
                "transaction_read_only": True,
                "row_count": len(records),
                "snapshot_sha256": checksum,
                "snapshot_size_bytes": len(payload),
                "snapshot_file": snapshot_path.as_posix(),
                "exported_at": datetime.now(UTC).isoformat(),
            }
            manifest_path.write_text(
                json.dumps(
                    manifest,
                    sort_keys=True,
                    indent=2,
                    ensure_ascii=False,
                    allow_nan=False,
                )
                + "\n",
                encoding="utf-8",
            )

            print("READ_ONLY_TRANSACTION=true")
            print(f"DATABASE_NAME={database_name}")
            print(f"ALEMBIC_REVISION={alembic_revision}")
            print(f"SOURCE={SOURCE}")
            print(f"SOURCE_VERSION={SOURCE_VERSION}")
            print(f"ROW_COUNT={len(records)}")
            print(f"SNAPSHOT_SHA256={checksum}")
            print(f"SNAPSHOT_SIZE_BYTES={len(payload)}")
            print(f"SNAPSHOT_FILE={snapshot_path}")
            print(f"MANIFEST_FILE={manifest_path}")
finally:
    engine.dispose()
PY

STATUS=${PIPESTATUS[0]}
printf 'COMMAND_EXIT_STATUS=%s\n' "$STATUS" | tee -a "$LOG"
exit "$STATUS"
```

## 5. Expected verification

For the previously verified live database snapshot, expected values are:

- database: `protein3d`;
- Alembic revision: `0002_pp15_go_annotations`;
- source version: `2026_04`;
- rows: 10;
- all 10 statuses: `resolved`;
- 10 distinct source accessions and 10 distinct non-null canonical UUIDs;
- each `source_id` equals the joined `protein_canonical_accession`;
- all joined `organism_id` values are `9606`;
- `mapping_canonical_accession` may be null and must not be treated as a mismatch.

These are regression expectations, not values to hard-code in the exporter. If the row count or predicates differ, retain the snapshot for diagnosis but do not proceed to canonical association staging until the discrepancy is explained.

## 6. Safety checks

- The first statement in the transaction sets `REPEATABLE READ READ ONLY`.
- Only SELECT statements are executed.
- No `session_scope`, ORM mutation, `commit`, `INSERT`, `UPDATE`, `DELETE`, DDL, MinIO upload, or artifact registration is performed.
- No credentials or database URL are written to the output.
- The export includes unresolved/missing-target states rather than filtering them away.
- The local manifest explicitly identifies the query contract and checksum; the Spark job must verify this manifest and expected checksum before reading the snapshot.
- Do not use `uniprot_secondary` as a fallback.
- Do not edit or commit generated files under `data/cache/pp18/` unless a separate task explicitly requires a checked-in fixture.

## 7. Handoff gate

After running the command, review the log and manifest. The next implementation step may proceed only if the snapshot is internally consistent and the checksum/row count are recorded. The Spark implementation will consume this explicit versioned local snapshot alongside the existing PP-17 crosswalk output; it will not query PostgreSQL.

If the environment requires the mapping snapshot to be portable outside the Codespace, define a separate immutable artifact-publication task. Do not silently upload/register it as part of this read-only export.
