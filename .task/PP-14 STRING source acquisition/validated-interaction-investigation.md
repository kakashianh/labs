# PP-14 — Read-only investigation of missing validated interactions

## 1. Purpose

Investigate why the pinned PP-14 STRING 12.5 run published a validated crosswalk and a rejected-interactions artifact, but did not publish a validated interaction artifact. The outcome must identify the earliest evidenced stage at which candidate interactions became zero or were rejected, or explicitly report which evidence is still missing.

This is an investigation of the existing run only. It is not a request to rerun STRING, change identity rules, relax confidence thresholds, modify PP-14 code, or replace the historical run.

## 2. Pinned run and known evidence

- Run ID: `bf341273-ba02-49a4-bd0d-546b4e3ab3cb`
- STRING release: `12.5`
- Taxon: `9606`
- Confidence threshold: `700`
- Cohort size: `10`
- Manifest URI:
  `s3://protein3d-artifacts/artifacts/raw/string/version=12.5/runs/bf341273-ba02-49a4-bd0d-546b4e3ab3cb/manifest-4ca3015628f6230c1175680e696cd528cb967e5685e877f9eca9b7821adbc38e.jsonl`
- Manifest SHA-256: `4ca3015628f6230c1175680e696cd528cb967e5685e877f9eca9b7821adbc38e`
- Existing crosswalk: 10 rows, 3 mapped and 7 unresolved.
- Existing PP-14 result: 0 unique edges, 0 accepted interactions, 1,766 out-of-cohort rows; no validated interaction artifact in the manifest.
- PP-17 confirms `validated_interactions=NOT_PUBLISHED`.
- PP-19 Step 0 confirms the manifest, selected artifacts, and PP-17/PP-18 lineage are internally consistent.

These values are investigation anchors, not values to force into the result. If the live manifest differs, stop and record the discrepancy.

## 3. Non-negotiable boundaries

This audit must:

- inspect only the pinned PP-14 run and the exact objects referenced by its manifest;
- verify manifest/artifact SHA-256 and byte sizes before interpreting payloads;
- read source files and existing local reports only;
- keep the PP-14 identity policy, confidence threshold, taxon, and cohort unchanged;
- make no database connections or writes;
- make no MinIO writes or deletes;
- not launch `string-crawl`, `string-identity-validate`, Spark ingestion, or canonical association staging;
- not publish, synthesize, or infer PPI edges;
- not treat the rejected-interactions artifact as validated input;
- not use raw STRING links as a PP-19 fallback.

The only permitted output is a local log under `data/reports/`.

## 4. Investigation questions

Answer these questions using evidence from the pinned run:

1. Does the manifest contain raw aliases, raw detailed links, a validated crosswalk, rejected interactions, and a quality report? Record each exact URI, status, size, checksum, schema version, and artifact metadata.
2. What are the actual field names and values in the quality report? Do not assume field names such as `mapped_proteins` or `unresolved_proteins`; print the complete JSON object because the earlier audit observed `None` for those guessed keys.
3. What are the actual headers, row counts, and representative redacted/non-sensitive rows of the raw aliases and detailed-links files? Confirm compression and delimiter from file bytes rather than filename assumptions.
4. Which source columns represent STRING protein identifiers, taxon, and confidence score? Record their exact names and observed value ranges; do not rename or reinterpret them.
5. Can the raw detailed-links file be independently counted by taxon and score threshold without changing any data? If so, report total rows, rows matching taxon 9606, rows meeting score >= 700, self-loops, and distinct endpoint IDs. If the source schema does not support a metric, report it as unavailable rather than guessing.
6. How do the validated crosswalk and its identity evidence relate to the source STRING identifiers? Report exact join coverage only where the source namespace and identifier are demonstrably compatible.
7. What do the PP-14 implementation and tests say about the publication gate for a validated interaction artifact? Identify the function/module and the precise condition that prevents publication, if the repository history and code make that determinable.
8. At what earliest evidenced stage does the count become zero: source filtering, endpoint identity/crosswalk matching, edge acceptance, validation, or manifest publication? Distinguish a proven cause from a hypothesis.

## 5. Grouped Codespaces command

Run from the repository root. This command downloads the exact manifest-selected PP-14 objects to a temporary directory, verifies their checksums and sizes, prints the complete quality report, and inspects the tabular file headers/row counts. It does not write to MinIO, PostgreSQL, or project staging. It writes the complete output to `data/reports/pp14-validated-interaction-investigation.log`.

The tabular inspection is deliberately schema-agnostic: it detects gzip by magic bytes, reads the first row as a header, and reports row counts without assuming STRING column names. It does not yet calculate score/taxon metrics; those must be calculated only after the observed headers are reviewed and mapped to documented STRING fields.

```bash
mkdir -p data/reports
set -o pipefail
LOG="data/reports/pp14-validated-interaction-investigation.log"

uv run --locked python - <<'PY' 2>&1 | tee "$LOG"
from __future__ import annotations

import csv
import gzip
import hashlib
import json
import tempfile
from pathlib import Path
from typing import Any

from protein3d.config import get_settings
from protein3d.ingestion.manifest import parse_jsonl_manifest
from protein3d.ingestion.minio_storage import MinioObjectStore
from protein3d.ingestion.spark_staging import _object_key_from_uri

BUCKET = "protein3d-artifacts"
MANIFEST_URI = (
    "s3://protein3d-artifacts/artifacts/raw/string/version=12.5/runs/"
    "bf341273-ba02-49a4-bd0d-546b4e3ab3cb/"
    "manifest-4ca3015628f6230c1175680e696cd528cb967e5685e877f9eca9b7821adbc38e.jsonl"
)
MANIFEST_SHA256 = (
    "4ca3015628f6230c1175680e696cd528cb967e5685e877f9eca9b7821adbc38e"
)

def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)

def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()

def open_text(path: Path):
    with path.open("rb") as stream:
        magic = stream.read(2)
    if magic == b"\x1f\x8b":
        return gzip.open(path, "rt", encoding="utf-8", newline="")
    return path.open("rt", encoding="utf-8", newline="")

def inspect_tsv(path: Path, label: str) -> None:
    print(f"\n===== {label} =====")
    with open_text(path) as stream:
        reader = csv.reader(stream, delimiter="\t")
        header = next(reader, None)
        require(header is not None, f"{label} is empty")
        print("COMPRESSION=" + ("gzip" if path.read_bytes()[:2] == b"\x1f\x8b" else "none"))
        print("HEADER=" + json.dumps(header, ensure_ascii=False))
        for index, row in enumerate(reader, start=1):
            if index <= 3:
                print(f"SAMPLE_ROW_{index}=" + json.dumps(row, ensure_ascii=False))
        print("DATA_ROWS=" + str(index if "index" in locals() else 0))

print("===== PP-14 VALIDATED INTERACTION INVESTIGATION =====")
print("DATABASE_ACCESS=NONE")
print("POSTGRES_WRITES=NONE")
print("MINIO_WRITES=NONE")
print("STAGING_WRITES=NONE")
print("CRAWL_OR_REVALIDATION=NONE")
print(f"MANIFEST_URI={MANIFEST_URI}")
print(f"EXPECTED_MANIFEST_SHA256={MANIFEST_SHA256}")

settings = get_settings()
require(settings.object_storage_bucket == BUCKET, "Unexpected configured object-storage bucket")
store = MinioObjectStore(
    endpoint=settings.object_storage_endpoint,
    bucket=settings.object_storage_bucket,
    access_key=settings.object_storage_access_key,
    secret_key=settings.object_storage_secret_key.get_secret_value(),
    secure=settings.object_storage_secure,
    timeout_seconds=settings.external_request_timeout_seconds,
)

with tempfile.TemporaryDirectory(prefix="protein3d-pp14-investigation-") as temp:
    root = Path(temp)
    manifest_path = root / "manifest.jsonl"
    manifest_size, manifest_checksum = store.get_file(
        _object_key_from_uri(MANIFEST_URI, BUCKET), manifest_path
    )
    require(manifest_checksum == MANIFEST_SHA256, "Pinned manifest checksum mismatch")
    print(f"MANIFEST_BYTES={manifest_size}")
    print(f"MANIFEST_SHA256={manifest_checksum}")

    records = parse_jsonl_manifest(manifest_path)
    downloaded: dict[str, Path] = {}
    print("\n===== EXACT MANIFEST RECORDS =====")
    for index, record in enumerate(records):
        metadata = record.get("metadata") or {}
        record_view = {
            "index": index,
            "artifact_name": metadata.get("artifact_name"),
            "status": record.get("status"),
            "source": record.get("source"),
            "source_version": record.get("source_version"),
            "schema_version": record.get("schema_version"),
            "object_uri": record.get("object_uri"),
            "checksum": record.get("checksum"),
            "size_bytes": record.get("size_bytes"),
            "metadata": metadata,
        }
        print(json.dumps(record_view, sort_keys=True, ensure_ascii=False))

        uri = record.get("object_uri")
        checksum = record.get("checksum")
        size_bytes = record.get("size_bytes")
        if not uri or not checksum or size_bytes is None:
            print(f"ARTIFACT_{index}_DOWNLOAD=SKIPPED_MISSING_INTEGRITY_METADATA")
            continue

        local_path = root / f"artifact-{index}.bin"
        actual_size, actual_checksum = store.get_file(
            _object_key_from_uri(str(uri), BUCKET), local_path
        )
        require(actual_size == int(size_bytes), f"Artifact {index} byte-size mismatch")
        require(actual_checksum == str(checksum), f"Artifact {index} SHA-256 mismatch")
        downloaded[str(metadata.get("artifact_name") or f"record-{index}")] = local_path
        print(
            f"ARTIFACT_{index}_INTEGRITY=VERIFIED "
            f"bytes={actual_size} sha256={actual_checksum}"
        )

    print("\n===== COMPLETE QUALITY REPORT =====")
    quality_path = next(
        (
            path for name, path in downloaded.items()
            if "quality" in name.lower()
        ),
        None,
    )
    require(quality_path is not None, "Manifest-selected quality report not found")
    quality = json.loads(quality_path.read_text(encoding="utf-8"))
    print(json.dumps(quality, indent=2, sort_keys=True, ensure_ascii=False))

    print("\n===== RAW TABULAR ARTIFACT DISCOVERY =====")
    for name, path in sorted(downloaded.items()):
        normalized = name.lower().replace("_", "-")
        if "alias" in normalized or "detailed" in normalized or "link" in normalized:
            inspect_tsv(path, name.upper().replace("-", "_"))

    print("\n===== VALIDATED / REJECTED INTERACTION MANIFEST STATUS =====")
    for index, record in enumerate(records):
        metadata = record.get("metadata") or {}
        artifact_name = str(metadata.get("artifact_name") or "").lower()
        if "interaction" in artifact_name:
            print(json.dumps({
                "record_index": index,
                "artifact_name": metadata.get("artifact_name"),
                "status": record.get("status"),
                "object_uri": record.get("object_uri"),
                "checksum": record.get("checksum"),
                "size_bytes": record.get("size_bytes"),
            }, sort_keys=True))

print("\n===== AUDIT RESULT =====")
print("AUDIT_RESULT=PASS")
print("INTERPRETATION=INSPECTED_PINNED_RUN_ONLY")
print("NEXT=MAP_OBSERVED_SOURCE_COLUMNS_AND_TRACE_PUBLICATION_GATE")
PY

STATUS=${PIPESTATUS[0]}
printf 'COMMAND_EXIT_STATUS=%s\n' "$STATUS" | tee -a "$LOG"
printf 'LOG_FILE=%s\n' "$LOG" | tee -a "$LOG"
```

## 6. Follow-up analysis after collecting the log

Do not write additional calculations until the observed headers and quality-report keys are available. Then perform a second, narrowly scoped read-only analysis:

- map exact raw STRING fields to protein A, protein B, taxon, and combined score using the release 12.5 source contract;
- independently count rows at the existing taxon and confidence threshold;
- compare distinct source endpoint identifiers with exact crosswalk STRING identifiers;
- inspect the implementation's existing filters and validated-artifact publication condition;
- reconcile every count against the quality report and rejected-interactions artifact.

For every count, state the input artifact, filter predicate, and whether it is a source-row count, unique-edge count, accepted-edge count, or rejected-row count. Do not compare unlike measures as if they were the same denominator.

## 7. Required investigation report

The final report must include:

| Area | Required evidence |
|---|---|
| Pinned source | Run ID, release, taxon, threshold, manifest URI and checksum |
| Artifact integrity | URI, status, size, checksum, schema for every manifest record |
| Quality report | Actual keys and values; no guessed field names |
| Raw aliases | Header, row count, compression, identifier namespace |
| Raw detailed links | Header, row count, score/taxon semantics, observed ranges |
| Crosswalk | Rows, exact join key, mapped/unresolved counts, evidence contract |
| Filtering | Counts after each existing filter, if reproducible from pinned inputs |
| Publication gate | Exact code location and condition, or explicitly unknown |
| Root cause | Proven cause(s), hypotheses, and remaining unknowns |
| Decision | Whether a new validated artifact can be produced without changing policy; no action taken by this audit |

## 8. Stop conditions and decision rules

- Any manifest or artifact checksum/size mismatch: stop and report integrity failure.
- Missing raw alias or detailed-links artifact: stop that branch of analysis and report unavailable evidence.
- Unknown source columns or score semantics: do not calculate taxon/score filtering metrics.
- If code inspection cannot establish why publication was skipped, report the gate as unresolved; do not infer a root cause from a zero count alone.
- If the evidence indicates the historical run had no eligible interactions under the existing rules, preserve that result.
- If the evidence indicates an implementation defect, document the exact defect and propose a separate fix for approval. Do not edit code or rerun the crawl in this task.
- Any proposal to change mapping policy, threshold, cohort, or identity requirements is out of scope and requires separate explicit review.

## 9. Completion criteria

- All available pinned manifest objects have verified integrity.
- Actual quality-report fields and raw source schemas/counts are recorded.
- The validated-artifact publication gate is traced to code or marked unknown.
- Proven causes are separated from hypotheses.
- No source policy, database state, MinIO object, or staging output was changed.
- The investigation log is attached to the task discussion; do not commit the local log.


## 10. Follow-up findings — raw detailed links × exact crosswalk

### 10.1 Execution and integrity

A second read-only analysis was executed in Codespaces against the local copies of the two pinned raw artifacts and the PP-17 crosswalk output.

- Log: `data/reports/pp14-raw-interaction-crosswalk-analysis.log`
- `AUDIT_RESULT=PASS`, `COMMAND_EXIT_STATUS=0`
- Database access: none; MinIO access: none; PostgreSQL writes: none; staging writes: none.
- Raw aliases SHA-256: `b65f730b993ed0c1bd72edf4565d3d425db42861101b29699704810e8f125680`, 19,777,800 bytes — verified.
- Raw detailed links SHA-256: `2c447172e6440e77d019a19ebfc608b9fa9cac6501461b432868f0b0d359ba51`, 103,004,268 bytes — verified.

The detailed-links header observed in the file is:

```text
protein1 protein2 neighborhood fusion cooccurence coexpression experimental database textmining combined_score
```

The aliases first line is:

```text
#string_protein_id<TAB>alias<TAB>source
```

The detailed-links file is the taxon-specific `9606.protein.links.detailed.txt.gz` source artifact. Its observed schema has two STRING protein identifiers and eight evidence/combined score columns; it does not contain a separate taxon column.

### 10.2 Exact mapped identifiers

The PP-17 crosswalk contains exactly three mapped STRING identifiers:

| STRING identifier | UniProt accession |
|---|---|
| `9606.ENSP00000363412` | `A0A024R161` |
| `9606.ENSP00000481091` | `A0A024R0Y4` |
| `9606.ENSP00000491117` | `A0A024R1R8` |

No additional STRING identifiers were treated as mapped for this analysis.

### 10.3 Raw source endpoint coverage

The parser read all 10,826,054 detailed-link rows and compared both endpoints against the exact three-ID mapped set.

| Measure | Rows |
|---|---:|
| Endpoint A belongs to mapped set | 883 |
| Endpoint B belongs to mapped set | 883 |
| Exactly one endpoint belongs to mapped set | 1,766 |
| Both endpoints belong to mapped set | **0** |
| Neither endpoint belongs to mapped set | 10,824,288 |
| Distinct mapped endpoint IDs observed | 3 |
| Unique source pairs with both endpoints mapped | **0** |

The endpoint-A and endpoint-B counts overlap only if a row has both endpoints mapped. Since the observed both-mapped count is zero, the two 883-row sets are disjoint for this run; their sum equals the 1,766 exactly-one-endpoint rows.

Representative exactly-one-mapped rows were observed, for example:

- `9606.ENSP00000009105` — `9606.ENSP00000363412`, combined score 173
- `9606.ENSP00000188312` — `9606.ENSP00000481091`, combined score 365
- `9606.ENSP00000215829` — `9606.ENSP00000491117`, combined score 292

No both-mapped examples exist because no row satisfied that predicate.

### 10.4 Confidence distribution

The observed `combined_score` distribution across all raw rows is:

| Combined score | Raw source rows |
|---|---:|
| 0–399 | 8,673,606 |
| 400–699 | 1,586,720 |
| 700–899 | 315,040 |
| 900–1000 | 250,688 |
| **700–1000 total** | **565,728** |

All four confidence bands for rows with both endpoints in the exact mapped set are zero, because the both-mapped endpoint count is already zero.

This establishes that the confidence threshold of 700 is not the earliest cause of the zero-edge result. There are 565,728 raw rows with combined score >=700, but none has both endpoints in the mapped cohort set. Lowering the threshold alone therefore cannot create an eligible edge in this pinned run.

### 10.5 Root cause and interpretation

**Proven root cause for the pinned run:** endpoint identity/crosswalk coverage is insufficient to form even one within-cohort source pair. Exactly 1,766 raw rows touch one of the three mapped proteins, but every such row has its other endpoint outside the exact mapped set. No raw source pair has both endpoints mapped.

This explains the existing crawler counters:

- `out_of_cohort=1,766` matches the independently measured exactly-one-mapped source-row count.
- `unique_edges=0` and `accepted=0` are consistent with zero both-mapped pairs.
- The quality report's zero confidence bands are scoped to interactions that reached the both-endpoints-mapped processing stage; they do **not** mean that all raw STRING scores are zero.
- The absence of a validated-interactions manifest artifact is consistent with there being no accepted interactions to publish.

This is a cohort mapping-coverage limitation, not evidence that the three proteins have no biological interactions. STRING functional association must also not be interpreted automatically as direct physical binding.

### 10.6 Scope and decision

The evidence supports preserving the historical PP-14 result and current policy. Do not lower the threshold, broaden alias matching, infer identities from gene symbols or sequence similarity, use raw STRING links as PP-19 input, or synthesize PPI edges.

Any future work to improve cohort mapping coverage or expand the cohort is a separate proposal requiring its own review and explicit approval. No crawler rerun, source-policy change, database write, MinIO write, or staging operation was performed as part of this follow-up.

### 10.7 Correction to the first runbook's raw-file inspection

The initial runbook's raw-artifact discovery loop filtered manifest records by `metadata.artifact_name`. The two raw manifest records instead identify their resources through `metadata.resource` (for example, `protein.aliases` and `protein.links.detailed`), so that loop did not print raw headers or row counts. The initial audit therefore verified raw artifact integrity but did not inspect their tabular payloads. The follow-up analysis above used the local raw files, re-verified their exact SHA-256 values, and directly inspected the detailed-links header and row counts. This correction supersedes any implication that the first runbook had already completed raw tabular inspection.
