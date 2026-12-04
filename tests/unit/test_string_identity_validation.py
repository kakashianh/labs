from __future__ import annotations

import gzip
import hashlib
import json
from pathlib import Path

import pytest

from protein3d.ingestion import string_identity_validation as validation
from protein3d.ingestion.string_identity import UniProtEnsemblEvidence
from protein3d.ingestion.uniprot_live_evidence import LiveEvidenceResult

pytestmark = pytest.mark.unit

ACCESSION = "A0A024R161"
ENSEMBL_ID = "ENSP00000363412"


def _live_result(accession: str = ACCESSION) -> LiveEvidenceResult:
    return LiveEvidenceResult(
        accession=accession,
        outcome="verified",
        source_url=f"https://rest.uniprot.org/uniprotkb/{accession}.json",
        retrieved_at="2026-12-04T00:00:00+00:00",
        http_status=200,
        response_sha256="a" * 64,
        primary_accession=accession,
        taxon_id=9606,
        observed_ensembl_ids=(ENSEMBL_ID, "ENSP00000999999"),
        error=None,
    )


def _write_aliases(path: Path) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt", encoding="utf-8") as stream:
        stream.write(
            "#string_protein_id\talias\tsource\n"
            f"9606.{ENSEMBL_ID}\t{ACCESSION}\tEnsembl_UniProt\n"
            "9606.ENSP00000000000\tA0A024QZ33\tEnsembl_UniProt\n"
            "9606.ENSP00000000001\tA0A024R161\tUniProt_AC\n"
            "10090.ENSP00000000002\tA0A024R161\tEnsembl_UniProt\n"
        )
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_validation_reports_verified_go_and_never_queries_no_go(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    aliases_file = tmp_path / "aliases.txt.gz"
    checksum = _write_aliases(aliases_file)
    monkeypatch.setattr(
        validation,
        "_read_only_cohort",
        lambda engine, sample_limit: (
            {
                ACCESSION: "11111111-1111-1111-1111-111111111111",
                "A0A024QZ33": "22222222-2222-2222-2222-222222222222",
            },
            {
                "11111111-1111-1111-1111-111111111111": ACCESSION,
                "22222222-2222-2222-2222-222222222222": "A0A024QZ33",
            },
        ),
    )
    monkeypatch.setattr(
        validation,
        "iter_ensembl_uniprot_aliases",
        lambda path, taxon_id: iter(
            [
                (f"9606.{ENSEMBL_ID}", ACCESSION, "Ensembl_UniProt"),
                ("9606.ENSP00000000000", "A0A024QZ33", "Ensembl_UniProt"),
                ("9606.ENSP00000999999", ACCESSION, "Ensembl_UniProt"),
            ]
        ),
    )
    calls: list[list[str]] = []

    def fake_live(
        accessions: list[str], *, timeout_seconds: float
    ) -> tuple[
        dict[str, LiveEvidenceResult],
        dict[str, tuple[UniProtEnsemblEvidence, ...]],
    ]:
        calls.append(accessions)
        return (
            {ACCESSION: _live_result()},
            {
                ACCESSION: (
                    UniProtEnsemblEvidence(ACCESSION, ENSEMBL_ID, 9606, "UniProtKB"),
                    UniProtEnsemblEvidence(ACCESSION, "ENSP00000999999", 9606, "UniProtKB"),
                )
            },
        )

    summary = validation.run_identity_validation(
        object(),  # type: ignore[arg-type]
        aliases_file=aliases_file,
        expected_aliases_sha256=checksum,
        output_path=tmp_path / "report" / "identity.jsonl",
        sample_limit=10,
        live_revalidator=fake_live,
    )

    assert calls == [[ACCESSION]]
    assert summary.cohort_size == 2
    assert summary.verified == 1
    assert summary.failed == 0
    assert summary.not_approved == 1
    records = [
        json.loads(line)
        for line in (tmp_path / "report" / "identity.jsonl").read_text().splitlines()
    ]
    assert records[0]["outcome"] == "not_approved_not_queried"
    assert records[0]["uniprotkb"] is None
    assert records[1]["outcome"] == "verified"
    assert records[1]["matching_string_ids"] == [f"9606.{ENSEMBL_ID}"]
    assert records[1]["aliases_artifact"]["sha256"] == checksum


def test_checksum_mismatch_fails_before_cohort_or_network(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    aliases_file = tmp_path / "aliases.txt.gz"
    _write_aliases(aliases_file)
    cohort_calls: list[bool] = []
    network_calls: list[bool] = []

    def fake_cohort_read(*args: object) -> tuple[dict[str, str], dict[str, str]]:
        cohort_calls.append(True)
        return (
            {ACCESSION: "11111111-1111-1111-1111-111111111111"},
            {"11111111-1111-1111-1111-111111111111": ACCESSION},
        )

    monkeypatch.setattr(validation, "_read_only_cohort", fake_cohort_read)

    def fake_live(
        *args: object, **kwargs: object
    ) -> tuple[
        dict[str, LiveEvidenceResult],
        dict[str, tuple[UniProtEnsemblEvidence, ...]],
    ]:
        network_calls.append(True)
        return {}, {}

    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        validation.run_identity_validation(
            object(),  # type: ignore[arg-type]
            aliases_file=aliases_file,
            expected_aliases_sha256="0" * 64,
            output_path=tmp_path / "report.jsonl",
            live_revalidator=fake_live,
        )
    assert cohort_calls == [True]
    assert network_calls == []
    failure_record = json.loads((tmp_path / "report.jsonl").read_text().strip())
    assert failure_record["reason_code"] == "checksum_mismatch"


def test_invalid_checksum_format_is_rejected(tmp_path: Path) -> None:
    aliases_file = tmp_path / "aliases.txt.gz"
    _write_aliases(aliases_file)
    with pytest.raises(ValueError, match="64 lowercase hexadecimal"):
        validation.run_identity_validation(
            object(),  # type: ignore[arg-type]
            aliases_file=aliases_file,
            expected_aliases_sha256="not-a-checksum",
            output_path=tmp_path / "report.jsonl",
        )


def test_missing_alias_artifact_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        validation.run_identity_validation(
            object(),  # type: ignore[arg-type]
            aliases_file=tmp_path / "missing.txt.gz",
            expected_aliases_sha256="0" * 64,
            output_path=tmp_path / "report.jsonl",
        )


def test_cli_requires_pinned_alias_checksum() -> None:
    from protein3d.cli import build_parser

    args = build_parser().parse_args(
        [
            "string-identity-validate",
            "--aliases-file",
            "data/cache/string/12.5/9606.protein.aliases.txt.gz",
            "--expected-aliases-sha256",
            "b" * 64,
            "--output",
            "data/reports/identity.jsonl",
            "--sample-limit",
            "10",
        ]
    )
    assert args.command == "string-identity-validate"
    assert args.expected_aliases_sha256 == "b" * 64
    assert args.sample_limit == 10


@pytest.mark.parametrize(
    ("alias_rows", "expected_reason"),
    [
        ([], "absent_alias"),
        ([("9606.ENSP00000999999", ACCESSION, "Ensembl_UniProt")], "identity_mismatch"),
    ],
)
def test_missing_or_mismatched_reviewed_alias_fails_closed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    alias_rows: list[tuple[str, str, str]],
    expected_reason: str,
) -> None:
    aliases_file = tmp_path / "aliases.txt.gz"
    checksum = _write_aliases(aliases_file)
    protein_uuid = "11111111-1111-1111-1111-111111111111"
    monkeypatch.setattr(
        validation,
        "_read_only_cohort",
        lambda engine, sample_limit: (
            {ACCESSION: protein_uuid},
            {protein_uuid: ACCESSION},
        ),
    )
    monkeypatch.setattr(
        validation,
        "iter_ensembl_uniprot_aliases",
        lambda path, taxon_id: iter(alias_rows),
    )

    def fake_live(
        accessions: list[str], *, timeout_seconds: float
    ) -> tuple[
        dict[str, LiveEvidenceResult],
        dict[str, tuple[UniProtEnsemblEvidence, ...]],
    ]:
        return (
            {ACCESSION: _live_result()},
            {ACCESSION: (UniProtEnsemblEvidence(ACCESSION, ENSEMBL_ID, 9606, "UniProtKB"),)},
        )

    summary = validation.run_identity_validation(
        object(),  # type: ignore[arg-type]
        aliases_file=aliases_file,
        expected_aliases_sha256=checksum,
        output_path=tmp_path / "identity.jsonl",
        live_revalidator=fake_live,
    )
    record = json.loads((tmp_path / "identity.jsonl").read_text().strip())
    assert summary.failed == 1
    assert record["reason_code"] == expected_reason


def test_live_uniprot_failure_is_reported_and_fails_closed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    aliases_file = tmp_path / "aliases.txt.gz"
    checksum = _write_aliases(aliases_file)
    protein_uuid = "11111111-1111-1111-1111-111111111111"
    monkeypatch.setattr(
        validation,
        "_read_only_cohort",
        lambda engine, sample_limit: (
            {ACCESSION: protein_uuid},
            {protein_uuid: ACCESSION},
        ),
    )
    monkeypatch.setattr(
        validation,
        "iter_ensembl_uniprot_aliases",
        lambda path, taxon_id: iter(()),
    )

    def failed_live(
        accessions: list[str], *, timeout_seconds: float
    ) -> tuple[
        dict[str, LiveEvidenceResult],
        dict[str, tuple[UniProtEnsemblEvidence, ...]],
    ]:
        failed = LiveEvidenceResult(
            accession=ACCESSION,
            outcome="request_failed",
            source_url=f"https://rest.uniprot.org/uniprotkb/{ACCESSION}.json",
            retrieved_at="2026-12-04T00:00:00+00:00",
            http_status=503,
            response_sha256="c" * 64,
            primary_accession=None,
            taxon_id=None,
            observed_ensembl_ids=(),
            error="HTTPError: UniProtKB returned HTTP 503",
        )
        return {ACCESSION: failed}, {}

    summary = validation.run_identity_validation(
        object(),  # type: ignore[arg-type]
        aliases_file=aliases_file,
        expected_aliases_sha256=checksum,
        output_path=tmp_path / "failure.jsonl",
        live_revalidator=failed_live,
    )
    record = json.loads((tmp_path / "failure.jsonl").read_text().strip())
    assert summary.failed == 1
    assert record["reason_code"] == "request_failure"
