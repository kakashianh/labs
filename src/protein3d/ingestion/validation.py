"""Reusable row-level validation and dataset quality reporting."""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class ValidationDisposition(StrEnum):
    """Action to take when a record violates a validation rule."""

    REJECT = "reject"
    QUARANTINE = "quarantine"
    WARNING = "warning"


@dataclass(frozen=True, slots=True)
class ValidationIssue:
    """Stable, machine-readable explanation for a record-level issue."""

    code: str
    field: str | None
    message: str
    disposition: ValidationDisposition


@dataclass(frozen=True, slots=True)
class FieldRule:
    """Declarative field constraints for source-adapter validators."""

    name: str
    expected_type: type | tuple[type, ...]
    required: bool = True
    minimum: int | float | None = None
    maximum: int | float | None = None
    allowed_values: frozenset[Any] | None = None


@dataclass(frozen=True, slots=True)
class ValidationResult:
    """A record plus its validation issues and resulting disposition."""

    accepted: bool
    quarantined: bool
    issues: tuple[ValidationIssue, ...]

    @property
    def reason_codes(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(issue.code for issue in self.issues))


@dataclass(slots=True)
class QualityReport:
    """Aggregate counts and reason-code frequencies for an ingestion batch."""

    total_records: int = 0
    accepted_records: int = 0
    rejected_records: int = 0
    quarantined_records: int = 0
    warning_count: int = 0
    reason_counts: Counter[str] = field(default_factory=Counter)

    def add(self, result: ValidationResult) -> None:
        self.total_records += 1
        if result.accepted:
            self.accepted_records += 1
        elif result.quarantined:
            self.quarantined_records += 1
        else:
            self.rejected_records += 1
        self.warning_count += sum(
            issue.disposition == ValidationDisposition.WARNING for issue in result.issues
        )
        self.reason_counts.update(result.reason_codes)

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_records": self.total_records,
            "accepted_records": self.accepted_records,
            "rejected_records": self.rejected_records,
            "quarantined_records": self.quarantined_records,
            "warning_count": self.warning_count,
            "reason_counts": dict(sorted(self.reason_counts.items())),
            "acceptance_rate": (
                self.accepted_records / self.total_records if self.total_records else 0.0
            ),
        }


class RecordValidator:
    """Validate required fields, types, ranges, allowed values and references."""

    def __init__(
        self,
        rules: tuple[FieldRule, ...],
        *,
        reject_unknown_fields: bool = False,
        reference_sets: Mapping[str, set[Any]] | None = None,
        reference_disposition: ValidationDisposition = ValidationDisposition.QUARANTINE,
    ) -> None:
        self.rules = rules
        self.reject_unknown_fields = reject_unknown_fields
        self.reference_sets = reference_sets or {}
        self.reference_disposition = reference_disposition

    def validate(self, record: Mapping[str, Any]) -> ValidationResult:
        issues: list[ValidationIssue] = []
        known_fields = {rule.name for rule in self.rules}
        for rule in self.rules:
            value = record.get(rule.name)
            if value is None:
                if rule.required:
                    issues.append(
                        ValidationIssue(
                            "MISSING_REQUIRED_FIELD",
                            rule.name,
                            f"Required field '{rule.name}' is missing",
                            ValidationDisposition.REJECT,
                        )
                    )
                continue
            numeric_types = (
                rule.expected_type
                if isinstance(rule.expected_type, tuple)
                else (rule.expected_type,)
            )
            if not isinstance(value, rule.expected_type) or (
                isinstance(value, bool) and any(item in {int, float} for item in numeric_types)
            ):
                issues.append(
                    ValidationIssue(
                        "INVALID_FIELD_TYPE",
                        rule.name,
                        f"Field '{rule.name}' has an invalid type",
                        ValidationDisposition.REJECT,
                    )
                )
                continue
            if rule.minimum is not None and value < rule.minimum:
                issues.append(
                    ValidationIssue(
                        "VALUE_BELOW_MINIMUM",
                        rule.name,
                        f"Field '{rule.name}' is below its minimum",
                        ValidationDisposition.REJECT,
                    )
                )
            if rule.maximum is not None and value > rule.maximum:
                issues.append(
                    ValidationIssue(
                        "VALUE_ABOVE_MAXIMUM",
                        rule.name,
                        f"Field '{rule.name}' exceeds its maximum",
                        ValidationDisposition.REJECT,
                    )
                )
            if rule.allowed_values is not None and value not in rule.allowed_values:
                issues.append(
                    ValidationIssue(
                        "VALUE_NOT_ALLOWED",
                        rule.name,
                        f"Field '{rule.name}' is not in the allowed set",
                        ValidationDisposition.REJECT,
                    )
                )
            if rule.name in self.reference_sets and value not in self.reference_sets[rule.name]:
                issues.append(
                    ValidationIssue(
                        "UNRESOLVED_REFERENCE",
                        rule.name,
                        f"Field '{rule.name}' does not resolve to a known reference",
                        self.reference_disposition,
                    )
                )

        if self.reject_unknown_fields:
            for name in sorted(set(record) - known_fields):
                issues.append(
                    ValidationIssue(
                        "UNEXPECTED_FIELD",
                        name,
                        f"Unexpected field '{name}' is not in the source contract",
                        ValidationDisposition.WARNING,
                    )
                )

        rejected = any(
            issue.disposition == ValidationDisposition.REJECT for issue in issues
        )
        quarantined = not rejected and any(
            issue.disposition == ValidationDisposition.QUARANTINE for issue in issues
        )
        return ValidationResult(
            accepted=not rejected and not quarantined,
            quarantined=quarantined,
            issues=tuple(issues),
        )


def find_duplicate_keys(
    records: list[Mapping[str, Any]], key_fields: tuple[str, ...]
) -> set[tuple[Any, ...]]:
    """Return duplicate stable-key tuples without dropping source rows."""
    if not key_fields:
        raise ValueError("At least one stable-key field is required")
    seen: set[tuple[Any, ...]] = set()
    duplicates: set[tuple[Any, ...]] = set()
    for record in records:
        key = tuple(record.get(field_name) for field_name in key_fields)
        if any(value is None for value in key):
            continue
        if key in seen:
            duplicates.add(key)
        seen.add(key)
    return duplicates
