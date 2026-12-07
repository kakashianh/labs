# PP-19A Step 3 — Local source availability and schema audit

## 1. Purpose and status

Determine whether the already-approved UniProt human reference-proteome snapshot and any exact mapping evidence needed by the Step 2 cohort scenarios are already available in the local workspace.

This is a read-only inventory and validation runbook. It does not select or materialize cohorts, calculate STRING coverage, resolve new mappings, or create PPI edges. It must not access the network or mutate source/cache/object-store/database/staging data.

## 2. Pinned contract

| Item | Required value |
|---|---|
| Organism | Human |
| NCBI taxon | \`9606\` |
| UniProt reference proteome | \`UP000005640\` |
| Candidate scenario targets | \`50\`, \`100\`, \`500\` |
| Minimum eligible unique canonical accessions | \`500\` |
| STRING release | \`12.5\` |
| STRING confidence threshold | \`700\` |
| PP-18 mapping contract | \`primary_uniprot_mapping_to_canonical_protein_v1\` |
| PP-18 mapping source version | \`2026_04\` |
| PP-18 snapshot SHA-256 | \`3d51e64c4b2a390ebf536e5eb79741a563af67d583b5abfe38593e30e92ce44a\` |

The known PP-18 snapshot contains only the 10 baseline mappings. It is not evidence of canonical UUID coverage for additional candidate accessions.

## 3. Safety boundaries

Allowed:
- Inspect repository status and filenames under likely local data/cache directories.
- Read local metadata and candidate files without modifying them.
- Calculate SHA-256 and byte sizes.
- Parse candidate metadata/schema in memory and report counts.
- Read the existing PP-18 snapshot and its manifest for contract verification.

Prohibited:
- Network access, UniProt/STRING requests, downloads, crawler execution, or refresh.
- PostgreSQL queries or writes in this step. Database mapping coverage is explicitly **NOT ASSESSED**.
- MinIO reads or writes; cache mutation; source/manifest edits.
- Cohort generation, Parquet staging, artifact publication, or PPI edge creation.
- Treating filenames alone as proof that a file is the approved reference-proteome snapshot.
- Guessing schema fields, silently coercing identifiers, or treating the 10-row PP-18 snapshot as expanded mapping evidence.

If no candidate source can be verified from its own content and metadata, report BLOCKED/MISSING. Do not attempt to repair the gap.

## 4. Execution

Run the following as one grouped command from the repository root. It writes only the execution log under \`data/reports/\`; the audit itself does not write source or analysis artifacts.

\`\`\`bash
set -o pipefail
mkdir -p data/reports
(
  set -Eeuo pipefail

  printf '%s\\n' '===== PP-19A STEP 3 LOCAL SOURCE READINESS AUDIT ====='
  date -u '+UTC=%Y-%m-%dT%H:%M:%SZ'
  printf '\\n%s\\n' '===== REPOSITORY STATE ====='
  git status --short
  printf 'HEAD='
  git rev-parse HEAD
  printf 'BRANCH='
  git branch --show-current

  printf '\\n%s\\n' '===== CANDIDATE FILE INVENTORY ====='
  python - <<'PY'
from pathlib import Path

roots = (Path("data"), Path("cache"))
extensions = {".json", ".jsonl", ".tsv", ".txt", ".csv", ".parquet", ".gz"}
terms = ("uniprot", "proteome", "UP000005640", "9606", "mapping", "crosswalk")
found = []
for root in roots:
    if not root.exists():
        continue
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        name = path.name.lower()
        if path.suffix.lower() in extensions and any(term.lower() in name for term in terms):
            found.append(path)
for path in sorted(found, key=lambda item: str(item)):
    print(f"CANDIDATE_FILE={path}\\tBYTES={path.stat().st_size}")
print(f"CANDIDATE_FILE_COUNT={len(found)}")
PY

  printf '\\n%s\\n' '===== KNOWN PP-18 SNAPSHOT CONTRACT ====='
  python - <<'PY'
import hashlib
import json
from pathlib import Path

snapshot = Path("data/cache/pp18/primary-uniprot-mappings.jsonl")
manifest_path = Path("data/cache/pp18/primary-uniprot-mappings.manifest.json")
expected_sha = "3d51e64c4b2a390ebf536e5eb79741a563af67d583b5abfe38593e30e92ce44a"
expected_schema = "pp18-primary-uniprot-mapping-snapshot-1.0"
expected_contract = "primary_uniprot_mapping_to_canonical_protein_v1"
expected_version = "2026_04"

if not snapshot.is_file() or not manifest_path.is_file():
    print("PP18_SNAPSHOT_STATUS=MISSING")
    print("EXPANDED_MAPPING_EVIDENCE=NOT_ESTABLISHED")
else:
    raw = snapshot.read_bytes()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    rows = [
        json.loads(line)
        for line in raw.decode("utf-8").splitlines()
        if line.strip()
    ]
    actual_sha = hashlib.sha256(raw).hexdigest()
    checks = {
        "sha256": actual_sha == expected_sha == manifest.get("snapshot_sha256"),
        "size": len(raw) == manifest.get("snapshot_size_bytes"),
        "row_count": len(rows) == manifest.get("row_count") == 10,
        "schema": manifest.get("schema_version") == expected_schema,
        "contract": manifest.get("query_contract") == expected_contract,
        "source": manifest.get("source") == "uniprot",
        "source_version": manifest.get("source_version") == expected_version,
        "read_only": manifest.get("transaction_read_only") is True,
    }
    print(f"PP18_SNAPSHOT_SHA256={actual_sha}")
    print(f"PP18_SNAPSHOT_BYTES={len(raw)}")
    print(f"PP18_SNAPSHOT_ROWS={len(rows)}")
    print(f"PP18_MANIFEST={json.dumps(manifest, sort_keys=True)}")
    for key, passed in checks.items():
        print(f"PP18_CHECK_{key.upper()}={'PASS' if passed else 'FAIL'}")
    if all(checks.values()):
        print("PP18_SNAPSHOT_STATUS=VERIFIED_BASELINE_ONLY")
    else:
        print("PP18_SNAPSHOT_STATUS=INVALID")
    print("EXPANDED_MAPPING_EVIDENCE=NOT_ESTABLISHED")
PY

  printf '\\n%s\\n' '===== REFERENCE-PROTEOME CANDIDATE CONTENT INSPECTION ====='
  python - <<'PY'
from pathlib import Path

terms = ("UP000005640", "reference proteome", "reference_proteome")
candidates = []
for root in (Path("data"), Path("cache")):
    if not root.exists():
        continue
    for path in root.rglob("*"):
        if path.is_file() and path.suffix.lower() in {".json", ".jsonl", ".tsv", ".txt", ".csv", ".gz", ".parquet"}:
            if any(term.lower() in path.name.lower() for term in terms):
                candidates.append(path)

if not candidates:
    print("REFERENCE_PROTEOME_CANDIDATES=0")
    print("REFERENCE_PROTEOME_STATUS=MISSING")
else:
    for path in sorted(candidates, key=lambda item: str(item)):
        print(f"REFERENCE_PROTEOME_CANDIDATE={path}")
        print("CANDIDATE_REQUIRES_CONTENT_AND_METADATA_VALIDATION=YES")
    print(f"REFERENCE_PROTEOME_CANDIDATES={len(candidates)}")
    print("REFERENCE_PROTEOME_STATUS=UNVERIFIED_CANDIDATES")
PY

  printf '\\n%s\\n' '===== AUDIT DECISION ====='
  printf '%s\\n' 'No candidate file is accepted based on filename alone.'
  printf '%s\\n' 'The actual snapshot schema and metadata must be reviewed before declaring it valid.'
  printf '%s\\n' 'Database mapping coverage is NOT ASSESSED in this step.'
  printf '%s\\n' 'If the approved UP000005640 snapshot is absent or cannot be verified locally, readiness is BLOCKED/MISSING.'
  printf '%s\\n' 'Even if the reference-proteome snapshot is verified, expanded exact mapping coverage remains UNKNOWN until approved mapping evidence is independently identified and validated.'
  printf '%s\\n' 'PP19_PRODUCTION_READINESS=BLOCKED'
  printf '%s\\n' 'PP19A_STEP3_AUDIT=COMPLETED'
) 2>&1 | tee data/reports/pp19a-step3-source-availability-audit.log

STATUS=\${PIPESTATUS[0]}
if [ "$STATUS" -eq 0 ]; then
  printf '%s\\n' 'AUDIT_RESULT=PASS' 'COMMAND_EXIT_STATUS=0' | tee -a data/reports/pp19a-step3-source-availability-audit.log
else
  printf 'AUDIT_RESULT=BLOCKED\\nCOMMAND_EXIT_STATUS=%s\\n' "$STATUS" | tee -a data/reports/pp19a-step3-source-availability-audit.log
fi
\`\`\`

## 5. Interpretation rules

The command above is an inventory, not a full approval decision. Review the candidate inventory and inspect the actual content/schema of any plausible reference-proteome candidate before classifying it.

A reference-proteome candidate is VERIFIED only when its own content and metadata establish:
- reference proteome \`UP000005640\`;
- organism/taxon \`9606\`;
- source release/version and retrieval/export metadata;
- actual record schema and the canonical accession field;
- byte size and SHA-256;
- at least 500 unique, valid, eligible canonical accessions after explicit duplicate, isoform, missing, invalid, and conflicting-taxon accounting.

Do not assume any field names or file format. Use the source's documented schema and report the actual names. If the file is compressed or Parquet, inspect it read-only using the repository's existing dependencies; do not rewrite or convert it.

Mapping evidence must be audited separately. The existing PP-18 snapshot can establish mappings only for its own 10 rows. Any larger mapping source must independently satisfy the approved exact-identity contract, source/version/checksum lineage, unique accession-to-UUID association, and canonical UUID integrity. Do not use a local STRING crosswalk as a substitute for a primary UniProt-to-canonical UUID mapping.

## 6. Required report fields

Record the following in the execution log or a later reviewed report:

- candidate file path, byte size, SHA-256, format, and metadata source;
- whether \`UP000005640\` and taxon \`9606\` are explicitly established;
- source release/version and retrieval/export metadata;
- actual schema field names and canonical accession field;
- total records, unique accessions, duplicates, isoforms, missing/invalid accessions, taxon conflicts, and eligible unique canonical accessions;
- whether the 500-member eligibility gate passes;
- PP-18 snapshot verification result and the fact that it contains only 10 baseline rows;
- any other exact mapping evidence found, with its contract, source version, checksum, row counts, status counts, and UUID uniqueness/integrity;
- database mapping coverage: \`NOT ASSESSED\`;
- final statuses and blockers.

Use these status values:
- \`REFERENCE_PROTEOME=VERIFIED\`, \`MISSING\`, or \`BLOCKED_UNVERIFIED\`;
- \`ELIGIBLE_POPULATION=PASS_500\` or \`BLOCKED_BELOW_500\` or \`UNKNOWN\`;
- \`EXPANDED_EXACT_MAPPING=VERIFIED\`, \`MISSING\`, or \`UNKNOWN\`;
- \`STEP3_READINESS=READY_FOR_SEPARATELY_APPROVED_STEP4\` or \`BLOCKED\`.

Do not report READY unless both the approved reference-proteome population and the exact mapping evidence required for the planned assessment are verified. A verified proteome snapshot alone is insufficient.

## 7. Acceptance criteria

- [ ] Inventory is local-only and read-only; no network, crawler, database, or MinIO access occurs.
- [ ] The PP-18 baseline snapshot is checked against its pinned checksum and manifest contract.
- [ ] The 10-row PP-18 snapshot is explicitly limited to baseline coverage.
- [ ] Candidate reference-proteome files are not accepted by filename alone.
- [ ] Actual schema and metadata are inspected before eligibility is assessed.
- [ ] The 500 unique canonical accession gate is explicit and fail-closed.
- [ ] Expanded exact mapping evidence is assessed separately from reference-proteome availability.
- [ ] Database mapping coverage is clearly marked NOT ASSESSED.
- [ ] No cohorts, mappings, PPI edges, staging datasets, or published artifacts are created.
- [ ] The final report preserves blockers and does not imply that PP-19 is unblocked.

## 8. Handoff

If Step 3 finds both a verified approved reference-proteome snapshot and sufficient verified exact mapping evidence already available locally, submit the evidence for review before requesting approval for cohort materialization and coverage analysis.

If either source is missing or unverified, stop and report the exact gap. Any acquisition, refresh, database read, mapping expansion, cache mutation, or artifact write requires a separate explicit scope and approval.
