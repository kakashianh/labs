"""Unit tests for row-level validation and quality reports."""

from typing import Any

import pytest

from protein3d.ingestion.validation import (
    FieldRule,
    QualityReport,
    RecordValidator,
    ValidationDisposition,
    find_duplicate_keys,
)


@pytest.mark.unit
def test_validator_accepts_record_with_required_types_and_ranges() -> None:
    validator = RecordValidator(
        (
            FieldRule("protein_a", str),
            FieldRule("protein_b", str),
            FieldRule("score", int, minimum=0, maximum=1000),
        )
    )
    result = validator.validate(
        {"protein_a": "9606.ENSP000001", "protein_b": "9606.ENSP000002", "score": 850}
    )
    assert result.accepted
    assert result.issues == ()


@pytest.mark.unit
def test_validator_rejects_missing_wrong_type_and_out_of_range_fields() -> None:
    validator = RecordValidator(
        (
            FieldRule("protein_a", str),
            FieldRule("score", int, minimum=0, maximum=1000),
        )
    )
    result = validator.validate({"score": 1200})
    assert not result.accepted
    assert set(result.reason_codes) == {
        "MISSING_REQUIRED_FIELD",
        "VALUE_ABOVE_MAXIMUM",
    }


@pytest.mark.unit
def test_validator_quarantines_unresolved_reference() -> None:
    validator = RecordValidator(
        (FieldRule("protein_id", str),),
        reference_sets={"protein_id": {"internal-uuid-1"}},
    )
    result = validator.validate({"protein_id": "unmapped-string-id"})
    assert not result.accepted
    assert result.quarantined
    assert result.reason_codes == ("UNRESOLVED_REFERENCE",)


@pytest.mark.unit
def test_unknown_fields_are_reported_as_warnings_without_dropping_record() -> None:
    validator = RecordValidator(
        (FieldRule("score", int),),
        reject_unknown_fields=True,
    )
    result = validator.validate({"score": 700, "new_source_field": "preserve-me"})
    assert result.accepted
    assert result.reason_codes == ("UNEXPECTED_FIELD",)
    assert result.issues[0].disposition == ValidationDisposition.WARNING


@pytest.mark.unit
def test_quality_report_aggregates_counts_and_reason_codes() -> None:
    validator = RecordValidator(
        (FieldRule("score", int, minimum=0, maximum=1000),),
        reference_sets={"score": {700, 800}},
    )
    report = QualityReport()
    report.add(validator.validate({"score": 800}))
    report.add(validator.validate({"score": 900}))
    report.add(validator.validate({}))
    summary = report.to_dict()
    assert summary["total_records"] == 3
    assert summary["accepted_records"] == 1
    assert summary["quarantined_records"] == 1
    assert summary["rejected_records"] == 1
    assert summary["acceptance_rate"] == pytest.approx(1 / 3)
    assert summary["reason_counts"]["UNRESOLVED_REFERENCE"] == 1


@pytest.mark.unit
def test_duplicate_keys_are_reported_without_dropping_records() -> None:
    records: list[dict[str, Any]] = [
        {"source": "string", "id_a": "A", "id_b": "B"},
        {"source": "string", "id_a": "B", "id_b": "A"},
        {"source": "string", "id_a": "A", "id_b": "B"},
        {"source": "string", "id_a": None, "id_b": "C"},
    ]
    assert find_duplicate_keys(records, ("id_a", "id_b")) == {("A", "B")}
