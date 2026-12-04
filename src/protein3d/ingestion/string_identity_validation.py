"""Isolated, read-only PP-14B.3 validation of approved STRING identity aliases."""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from protein3d.ingestion.string_client import iter_ensembl_uniprot_aliases
from protein3d.ingestion.string_crawler import _cohort_snapshot
from protein3d.ingestion.string_identity import (
    UniProtEnsemblEvidence,
    normalize_ensembl_protein_id,
)
from protein3d.ingestion.uniprot_live_evidence import (
    APPROVED_ENSEMBL_BY_ACCESSION,
    LiveEvidenceResult,
    revalidate_approved_accessions,
    verified_string_alias,
)
from protein3d.metadata.models import Protein

SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")
REPORT_SCHEMA_VERSION = "pp-14b.3-identity-validation-1.0"


@dataclass(frozen=True, slots=True)
class IdentityValidationSummary:
    cohort_size: int
    verified: int
    failed: int
    not_approved: int
    aliases_sha256: str
    report_path: str


LiveRevalidator = Callable[
    ...,
    tuple[
        dict[str, LiveEvidenceResult],
        dict[str, tuple[UniProtEnsemblEvidence, ...]],
    ],
]


def _read_only_cohort(
    engine: Engine, sample_limit: int | None
) -> tuple[dict[str, str], dict[str, str | None]]:
    """Read the existing PP-12A/PP-15 cohort inside a PostgreSQL READ ONLY transaction."""
    if sample_limit is not None and sample_limit < 1:
        raise ValueError("sample_limit must be positive")
    with engine.connect() as connection:
        with connection.begin():
            connection.exec_driver_sql("SET TRANSACTION READ ONLY")
            with Session(bind=connection) as session:
                cohort = _cohort_snapshot(session, 9606, sample_limit)
                original_by_uuid: dict[str, str | None] = {}
                for protein_id in set(cohort.values()):
                    protein = session.get(Protein, uuid.UUID(protein_id))
                    if protein is not None:
                        original_by_uuid[protein_id] = protein.canonical_accession
                return cohort, original_by_uuid


def _is_reviewed_ensembl_candidate(string_id: str, expected_ensembl_id: str) -> bool:
    """Reject other valid UniProt xrefs; only the reviewed stable ID may pass."""
    taxon, separator, stable_id = string_id.partition(".")
    if taxon != "9606" or not separator:
        return False
    try:
        return normalize_ensembl_protein_id(stable_id) == normalize_ensembl_protein_id(
            expected_ensembl_id
        )
    except ValueError:
        return False


def _write_jsonl(path: Path, records: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    try:
        with temporary.open("w", encoding="utf-8", newline="\n") as stream:
            for record in records:
                stream.write(
                    json.dumps(
                        record,
                        sort_keys=True,
                        separators=(",", ":"),
                        ensure_ascii=False,
                        allow_nan=False,
                    )
                    + "\n"
                )
            stream.flush()
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def run_identity_validation(
    engine: Engine,
    *,
    aliases_file: Path,
    expected_aliases_sha256: str,
    output_path: Path,
    sample_limit: int | None = None,
    timeout_seconds: float = 15.0,
    live_revalidator: LiveRevalidator = revalidate_approved_accessions,
) -> IdentityValidationSummary:
    """Validate approved aliases without STRING links ingestion or database writes."""
    expected_checksum = expected_aliases_sha256.strip().lower()
    if not SHA256_PATTERN.fullmatch(expected_checksum):
        raise ValueError("expected_aliases_sha256 must be 64 lowercase hexadecimal characters")
    if timeout_seconds <= 0:
        raise ValueError("timeout_seconds must be positive")
    if not aliases_file.is_file():
        raise FileNotFoundError(f"STRING aliases artifact does not exist: {aliases_file}")

    raw_aliases = aliases_file.read_bytes()
    actual_checksum = hashlib.sha256(raw_aliases).hexdigest()
    cohort, original_by_uuid = _read_only_cohort(engine, sample_limit)
    if actual_checksum != expected_checksum:
        run_timestamp = datetime.now(UTC).isoformat()
        failure_records = [
            {
                "run_timestamp": run_timestamp,
                "schema_version": REPORT_SCHEMA_VERSION,
                "string_release": "12.5",
                "taxon_id": 9606,
                "original_accession": original_by_uuid.get(protein_uuid),
                "canonical_accession": accession,
                "protein_uuid": protein_uuid,
                "policy_decision": (
                    "GO" if accession in APPROVED_ENSEMBL_BY_ACCESSION else "NO_GO"
                ),
                "outcome": "checksum_mismatch",
                "reason_code": "checksum_mismatch",
                "aliases_artifact": {
                    "path": str(aliases_file),
                    "size_bytes": len(raw_aliases),
                    "sha256": actual_checksum,
                    "expected_sha256": expected_checksum,
                },
                "uniprotkb": None,
            }
            for accession, protein_uuid in sorted(cohort.items())
        ]
        _write_jsonl(output_path, failure_records)
        raise ValueError(
            "STRING aliases SHA-256 mismatch: "
            f"expected={expected_checksum}, actual={actual_checksum}"
        )

    aliases_by_accession: dict[str, list[tuple[str, str, str]]] = defaultdict(list)
    for string_id, alias, source in iter_ensembl_uniprot_aliases(aliases_file, taxon_id=9606):
        aliases_by_accession[alias].append((string_id, alias, source))

    approved_in_cohort = sorted(set(cohort).intersection(APPROVED_ENSEMBL_BY_ACCESSION))
    live_results, evidence_by_accession = live_revalidator(
        approved_in_cohort, timeout_seconds=timeout_seconds
    )

    run_timestamp = datetime.now(UTC).isoformat()
    records: list[dict[str, Any]] = []
    verified_count = 0
    failed_count = 0
    not_approved_count = 0

    for accession, protein_uuid in sorted(cohort.items()):
        expected_ensembl = APPROVED_ENSEMBL_BY_ACCESSION.get(accession)
        base: dict[str, Any] = {
            "run_timestamp": run_timestamp,
            "schema_version": REPORT_SCHEMA_VERSION,
            "string_release": "12.5",
            "taxon_id": 9606,
            "original_accession": original_by_uuid.get(protein_uuid),
            "canonical_accession": accession,
            "protein_uuid": protein_uuid,
            "policy_decision": "GO" if expected_ensembl else "NO_GO",
            "expected_ensembl_id": expected_ensembl,
            "policy_note": (
                "one_to_many_uniprot_ensembl_xref_caveat" if accession == "A0A024R0Y4" else None
            ),
            "aliases_artifact": {
                "path": str(aliases_file),
                "size_bytes": len(raw_aliases),
                "sha256": actual_checksum,
            },
        }

        if expected_ensembl is None:
            not_approved_count += 1
            base.update(
                {
                    "outcome": "not_approved_not_queried",
                    "reason_code": "not_approved_not_queried",
                    "observed_ensembl_ids": [],
                    "matching_string_ids": [],
                    "alias_source_namespaces": [],
                    "uniprotkb": None,
                }
            )
            records.append(base)
            continue

        live_result = live_results.get(accession)
        evidence = evidence_by_accession.get(accession, ())
        candidates = aliases_by_accession.get(accession, [])
        matches = [
            string_id
            for string_id, alias, source in candidates
            if _is_reviewed_ensembl_candidate(string_id, expected_ensembl)
            and verified_string_alias(
                string_id=string_id,
                alias=alias,
                source=source,
                taxon_id=9606,
                accession=accession,
                evidence=evidence,
            )
        ]
        if live_result is None or live_result.outcome == "request_failed":
            error_text = live_result.error if live_result is not None else ""
            if error_text and (
                "Invalid UniProtKB JSON" in error_text
                or "missing primaryAccession" in error_text
                or "missing uniProtKBCrossReferences" in error_text
            ):
                outcome, reason = "malformed_response", "malformed_response"
            else:
                outcome, reason = "request_failed", "request_failure"
            failed_count += 1
        elif live_result.taxon_id is not None and live_result.taxon_id != 9606:
            outcome, reason = "identity_mismatch", "wrong_taxonomy"
            failed_count += 1
        elif live_result.outcome != "verified":
            outcome, reason = "identity_mismatch", "identity_mismatch"
            failed_count += 1
        elif not matches:
            outcome = "alias_not_verified"
            reason = "absent_alias" if not candidates else "identity_mismatch"
            failed_count += 1
        else:
            outcome, reason = "verified", "verified"
            verified_count += 1

        base.update(
            {
                "outcome": outcome,
                "reason_code": reason,
                "observed_ensembl_ids": (
                    list(live_result.observed_ensembl_ids) if live_result else []
                ),
                "matching_string_ids": sorted(set(matches)),
                "candidate_string_aliases": [
                    {"string_id": item[0], "alias": item[1], "source_namespace": item[2]}
                    for item in candidates
                ],
                "alias_source_namespaces": sorted({item[2] for item in candidates}),
                "uniprotkb": live_result.to_dict() if live_result else None,
            }
        )
        records.append(base)

    _write_jsonl(output_path, records)
    return IdentityValidationSummary(
        cohort_size=len(cohort),
        verified=verified_count,
        failed=failed_count,
        not_approved=not_approved_count,
        aliases_sha256=actual_checksum,
        report_path=str(output_path),
    )
