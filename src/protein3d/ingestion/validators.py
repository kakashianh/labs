"""Source-contract validators built on the shared PP-16 validation framework."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from protein3d.ingestion.validation import (
    FieldRule,
    RecordValidator,
    ValidationDisposition,
    ValidationIssue,
    ValidationResult,
)


def _append_issue(
    result: ValidationResult,
    code: str,
    field: str,
    message: str,
    disposition: ValidationDisposition = ValidationDisposition.REJECT,
) -> ValidationResult:
    issue = ValidationIssue(code, field, message, disposition)
    issues = (*result.issues, issue)
    rejected = any(item.disposition == ValidationDisposition.REJECT for item in issues)
    quarantined = not rejected and any(
        item.disposition == ValidationDisposition.QUARANTINE for item in issues
    )
    return ValidationResult(
        accepted=not rejected and not quarantined,
        quarantined=quarantined,
        issues=issues,
    )


def validate_structure_metadata(record: Mapping[str, Any]) -> ValidationResult:
    """Validate the shared structure metadata contract before persistence."""
    validator = RecordValidator(
        (
            FieldRule("structure_id", str),
            FieldRule("source", str),
            FieldRule("source_structure_id", str),
            FieldRule("format", str, allowed_values=frozenset({"pdb", "cif", "mmcif"})),
            FieldRule("artifact_uri", str),
            FieldRule("schema_version", str),
            FieldRule("protein_id", str, required=False),
            FieldRule("chain_id", str, required=False),
            FieldRule("checksum", str, required=False),
            FieldRule("source_version", str, required=False),
        )
    )
    result = validator.validate(record)
    uri = record.get("artifact_uri")
    if isinstance(uri, str) and not uri.startswith("s3://"):
        result = _append_issue(
            result, "INVALID_ARTIFACT_URI", "artifact_uri", "Artifact URI must use s3://"
        )
    return result


def validate_ppi_edge(record: Mapping[str, Any]) -> ValidationResult:
    """Validate PPI endpoints, evidence and source-confidence semantics."""
    validator = RecordValidator(
        (
            FieldRule("source_protein_id", str),
            FieldRule("target_protein_id", str),
            FieldRule("evidence", list),
            FieldRule("source", str),
            FieldRule("source_version", str),
            FieldRule(
                "directionality",
                str,
                allowed_values=frozenset({"directed", "undirected"}),
            ),
            FieldRule("schema_version", str),
            FieldRule("confidence", dict, required=False),
        )
    )
    result = validator.validate(record)
    source_id = record.get("source_protein_id")
    target_id = record.get("target_protein_id")
    if isinstance(source_id, str) and source_id == target_id:
        result = _append_issue(
            result, "SELF_INTERACTION", "target_protein_id", "PPI self-interaction requires review"
        )
    evidence = record.get("evidence")
    if isinstance(evidence, list) and not evidence:
        result = _append_issue(
            result, "MISSING_EVIDENCE", "evidence", "At least one evidence record is required"
        )
    confidence = record.get("confidence")
    if isinstance(confidence, dict):
        value = confidence.get("value")
        scale = confidence.get("scale")
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            result = _append_issue(
                result,
                "INVALID_CONFIDENCE_VALUE",
                "confidence.value",
                "Confidence value must be numeric",
            )
        elif scale == "0..1" and not 0 <= value <= 1:
            result = _append_issue(
                result,
                "CONFIDENCE_OUT_OF_RANGE",
                "confidence.value",
                "Confidence value is outside the declared 0..1 scale",
            )
        elif scale == "0..1000" and not 0 <= value <= 1000:
            result = _append_issue(
                result,
                "CONFIDENCE_OUT_OF_RANGE",
                "confidence.value",
                "Confidence value is outside the declared 0..1000 scale",
            )
        elif not isinstance(scale, str):
            result = _append_issue(
                result,
                "MISSING_CONFIDENCE_SCALE",
                "confidence.scale",
                "Confidence scale must be declared",
            )
        elif scale not in {"0..1", "0..1000"}:
            result = _append_issue(
                result,
                "UNKNOWN_CONFIDENCE_SCALE",
                "confidence.scale",
                "Unknown confidence scale; preserve raw value for review",
                ValidationDisposition.WARNING,
            )
    return result


def validate_id_mapping(record: Mapping[str, Any]) -> ValidationResult:
    """Validate external identifier mapping state against PP-10/PP-12 semantics."""
    validator = RecordValidator(
        (
            FieldRule("source", str),
            FieldRule("source_id", str),
            FieldRule(
                "mapping_status",
                str,
                allowed_values=frozenset(
                    {"resolved", "merged", "deprecated", "unresolved", "ambiguous"}
                ),
            ),
            FieldRule("source_version", str),
            FieldRule("protein_id", str, required=False),
            FieldRule("uniprot_accession", str, required=False),
            FieldRule("mapping_evidence", str, required=False),
        )
    )
    result = validator.validate(record)
    status = record.get("mapping_status")
    protein_id = record.get("protein_id")
    accession = record.get("uniprot_accession")
    if status in {"resolved", "merged"} and protein_id is None:
        result = _append_issue(
            result,
            "MISSING_INTERNAL_PROTEIN_ID",
            "protein_id",
            "Resolved and merged mappings require an internal protein UUID",
        )
    if status in {"unresolved", "ambiguous"} and protein_id is not None:
        result = _append_issue(
            result,
            "UNSAFE_INTERNAL_PROTEIN_ID",
            "protein_id",
            "Unresolved and ambiguous mappings cannot reference an internal protein",
        )
    if status == "resolved" and accession is None:
        result = _append_issue(
            result,
            "MISSING_UNIPROT_ACCESSION",
            "uniprot_accession",
            "Resolved mappings require a canonical UniProt accession",
        )
    return result


def validate_go_annotation(record: Mapping[str, Any]) -> ValidationResult:
    """Validate GO identifier, evidence and annotation release provenance."""
    validator = RecordValidator(
        (
            FieldRule("protein_id", str),
            FieldRule("go_id", str),
            FieldRule("evidence_code", str),
            FieldRule("source_version", str),
            FieldRule("schema_version", str),
            FieldRule("qualifier", str, required=False),
            FieldRule("reference", str, required=False),
            FieldRule("assigned_by", str, required=False),
        )
    )
    result = validator.validate(record)
    go_id = record.get("go_id")
    if isinstance(go_id, str) and re.fullmatch(r"GO:\\d{7}", go_id) is None:
        result = _append_issue(
            result, "INVALID_GO_ID", "go_id", "GO identifier must match GO: followed by 7 digits"
        )
    return result
