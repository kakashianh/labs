"""Unit tests for chunk selection and cross-chunk UniProt reconciliation."""

from __future__ import annotations

import json
from http.client import HTTPMessage
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from urllib.error import HTTPError, URLError

import pytest
from sqlalchemy.orm import Session

from protein3d.cli import build_parser
from protein3d.config import Settings
from protein3d.ingestion.uniprot_resolution import (
    UniProtIdMappingClient,
    UniProtMappingError,
    _atomic_write_json,
    _cache_path,
    _chunk_accessions,
    _cross_chunk_candidate_owners,
    _ensure_no_failed_ids,
    _load_cache_snapshot,
    _store_mapping_snapshot,
    _validate_mapping_payload,
    run_accession_resolution,
)
from protein3d.metadata.models import ProteinIdMapping


@pytest.mark.unit
def test_chunk_selection_covers_sorted_sample_without_overlap() -> None:
    cohort = [
        "Q9Y6K9",
        "P06493",
        "A0A024QZ33",
        "A0A024QZ42",
        "A0A024QZP7",
        "A0A024QZW4",
        "A0A024QZX5",
        "A0A024R0K5",
        "A0A024R0Y4",
        "A0A024R214",
    ]
    chunks = [
        _chunk_accessions(
            cohort,
            sample_limit=10,
            chunk_size=2,
            chunk_index=index,
        )
        for index in range(5)
    ]
    flattened = [accession for chunk in chunks for accession in chunk]
    assert len(flattened) == 10
    assert len(set(flattened)) == 10
    assert flattened == sorted(cohort)


@pytest.mark.unit
def test_chunk_selection_preserves_sample_limit_and_default_first_chunk() -> None:
    cohort = ["Q9Y6K9", "P06493", "A0A024QZ33"]
    first_chunk = _chunk_accessions(
        cohort,
        sample_limit=2,
        chunk_size=1,
        chunk_index=None,
    )
    all_accessions = _chunk_accessions(
        cohort,
        sample_limit=None,
        chunk_size=None,
        chunk_index=None,
    )
    assert first_chunk == ["A0A024QZ33"]
    assert all_accessions == sorted(cohort)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("chunk_size", "chunk_index", "sample_limit", "message"),
    [
        (None, 0, None, "requires chunk_size"),
        (0, 0, None, "chunk_size must be positive"),
        (2, -1, None, "chunk_index must be non-negative"),
        (2, 0, 0, "sample_limit must be positive"),
    ],
)
def test_chunk_selection_rejects_invalid_arguments(
    chunk_size: int | None,
    chunk_index: int | None,
    sample_limit: int | None,
    message: str,
) -> None:
    with pytest.raises(ValueError, match=message):
        _chunk_accessions(
            ["P06493"],
            sample_limit=sample_limit,
            chunk_size=chunk_size,
            chunk_index=chunk_index,
        )


@pytest.mark.unit
def test_candidate_ownership_detects_cross_chunk_many_to_one() -> None:
    first = SimpleNamespace(
        source_id="A0A024QZ33",
        mapping_evidence=json.dumps({"candidates": ["P06493"]}),
    )
    second = SimpleNamespace(
        source_id="A0A024QZ42",
        mapping_evidence=json.dumps({"candidates": ["P06493"]}),
    )
    third = SimpleNamespace(
        source_id="A0A024QZP7",
        mapping_evidence=json.dumps({"candidates": ["Q9Y6K9"]}),
    )
    rows = [first, second, third]
    owners = _cross_chunk_candidate_owners(cast(list[ProteinIdMapping], rows))
    assert owners["P06493"] == {"A0A024QZ33", "A0A024QZ42"}
    assert owners["Q9Y6K9"] == {"A0A024QZP7"}


@pytest.mark.unit
def test_candidate_ownership_ignores_malformed_evidence() -> None:
    row = SimpleNamespace(source_id="A0A024QZ33", mapping_evidence="{invalid")
    owners = _cross_chunk_candidate_owners(cast(list[ProteinIdMapping], [row]))
    assert owners == {}


@pytest.mark.unit
def test_valid_cache_payload_requires_exact_outcome_partition() -> None:
    payload: dict[str, Any] = {
        "cache_schema_version": 3,
        "accessions": ["A0A024QZ33", "A0A024QZ42"],
        "source_version": "2026_04",
        "retrieved_at": "2026-12-02T10:00:00+00:00",
        "job_id": "job-123",
        "results": {"A0A024QZ33": [{"primaryAccession": "P06493"}]},
        "normalized_results": {
            "A0A024QZ33": [
                {
                    "primaryAccession": "P06493",
                    "organism": {"taxonId": 9606},
                    "target_accession": "P06493",
                    "raw_target": {"primaryAccession": "P06493"},
                    "metadata_source": "idmapping",
                    "metadata_retrieved_at": "2026-12-02T10:00:00+00:00",
                    "metadata_outcome": "verified",
                }
            ]
        },
        "metadata_lookups": 0,
        "failed_ids": [],
        "no_result_ids": ["A0A024QZ42"],
    }
    assert _validate_mapping_payload(payload, payload["accessions"])
    incomplete = {**payload, "no_result_ids": []}
    assert not _validate_mapping_payload(incomplete, payload["accessions"])
    wrong_chunk = {**payload, "accessions": ["A0A024QZ33"]}
    assert not _validate_mapping_payload(wrong_chunk, ["A0A024QZ33", "A0A024QZ42"])


@pytest.mark.unit
def test_failed_ids_are_not_classified_as_authoritative_unresolved() -> None:
    with pytest.raises(UniProtMappingError, match="no database rows were written"):
        _ensure_no_failed_ids({"failed_ids": ["A0A024QZ33"]})
    _ensure_no_failed_ids({"failed_ids": []})


@pytest.mark.unit
def test_atomic_cache_write_replaces_snapshot_without_temp_file(tmp_path: Path) -> None:
    target = tmp_path / "snapshot.json"
    target.write_text('{"old": true}', encoding="utf-8")
    _atomic_write_json(target, {"new": True})
    assert json.loads(target.read_text(encoding="utf-8")) == {"new": True}
    assert list(tmp_path.iterdir()) == [target]


@pytest.mark.unit
def test_cli_exposes_explicit_cache_refresh_flag() -> None:
    args = build_parser().parse_args(
        [
            "uniprot-resolve",
            "--sample-limit",
            "10",
            "--chunk-size",
            "2",
            "--chunk-index",
            "0",
            "--refresh-cache",
        ]
    )
    assert args.refresh_cache is True


@pytest.mark.unit
def test_mapping_client_preserves_service_failed_ids_and_job_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_request(
        url: str, *, data: bytes | None, timeout: float, retries: int
    ) -> tuple[Any, dict[str, str]]:
        if url.endswith("/idmapping/run"):
            return {"jobId": "job-123"}, {}
        if "/idmapping/status/" in url:
            return {"jobStatus": "FINISHED", "failedIds": ["A0A024QZ33"]}, {}
        return {"results": []}, {"x-uniprot-release": "2026_04"}

    monkeypatch.setattr("protein3d.ingestion.uniprot_resolution._request_json", fake_request)
    client = UniProtIdMappingClient(poll_interval_seconds=0, max_polls=1)
    grouped, failed_ids, release = client.map_accessions(["A0A024QZ33"])
    assert grouped == {}
    assert failed_ids == {"A0A024QZ33"}
    assert release == "2026_04"
    assert client.last_job_id == "job-123"


@pytest.mark.unit
def test_mapping_client_accepts_string_targets(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_request(
        url: str, *, data: bytes | None, timeout: float, retries: int
    ) -> tuple[Any, dict[str, str]]:
        if url.endswith("/idmapping/run"):
            return {"jobId": "job-string-target"}, {}
        if "/idmapping/status/" in url:
            return {"jobStatus": "FINISHED"}, {}
        return {"results": [{"from": "A0A024QZ33", "to": "P06493"}]}, {
            "x-uniprot-release": "2026_04"
        }

    monkeypatch.setattr("protein3d.ingestion.uniprot_resolution._request_json", fake_request)
    client = UniProtIdMappingClient(poll_interval_seconds=0, max_polls=1)
    grouped, failed_ids, _ = client.map_accessions(["A0A024QZ33"])
    assert grouped == {"A0A024QZ33": ["P06493"]}
    assert failed_ids == set()


@pytest.mark.unit
def test_uniprotkb_metadata_client_extracts_primary_accession_and_taxonomy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    requested_urls: list[str] = []

    def fake_request(
        url: str, *, data: bytes | None, timeout: float, retries: int
    ) -> tuple[Any, dict[str, str]]:
        requested_urls.append(url)
        return {
            "primaryAccession": "P06493",
            "organism": {"taxonId": 9606},
            "entryType": "UniProtKB reviewed (Swiss-Prot)",
        }, {}

    monkeypatch.setattr("protein3d.ingestion.uniprot_resolution._request_json", fake_request)
    client = UniProtIdMappingClient()
    metadata = client.get_entry_metadata("P06493")
    assert metadata["primaryAccession"] == "P06493"
    assert metadata["organism"]["taxonId"] == 9606
    assert requested_urls == ["https://rest.uniprot.org/uniprotkb/P06493.json"]


@pytest.mark.unit
@pytest.mark.parametrize(
    ("payload", "message"),
    [
        ({"organism": {"taxonId": 9606}}, "lacks a valid primary accession or taxon ID"),
        (
            {"primaryAccession": "P06493", "organism": {"taxonId": "9606"}},
            "lacks a valid primary accession or taxon ID",
        ),
    ],
)
def test_uniprotkb_metadata_client_rejects_incomplete_metadata(
    monkeypatch: pytest.MonkeyPatch,
    payload: dict[str, Any],
    message: str,
) -> None:
    def fake_request(
        url: str, *, data: bytes | None, timeout: float, retries: int
    ) -> tuple[Any, dict[str, str]]:
        return payload, {}

    monkeypatch.setattr("protein3d.ingestion.uniprot_resolution._request_json", fake_request)
    with pytest.raises(UniProtMappingError, match=message):
        UniProtIdMappingClient().get_entry_metadata("P06493")


@pytest.mark.unit
@pytest.mark.parametrize(
    ("failure", "message"),
    [
        (
            HTTPError(
                "https://rest.uniprot.org/uniprotkb/P06493.json",
                404,
                "Not Found",
                HTTPMessage(),
                None,
            ),
            "HTTP 404",
        ),
        (URLError("timed out"), "request failed after retries"),
        ("malformed-json", "request failed after retries"),
    ],
)
def test_uniprotkb_metadata_client_fails_closed_on_http_timeout_or_malformed_json(
    monkeypatch: pytest.MonkeyPatch,
    failure: Exception | str,
    message: str,
) -> None:
    class _Response:
        headers: dict[str, str] = {}

        def __enter__(self) -> _Response:
            return self

        def __exit__(self, *args: Any) -> None:
            return None

        def read(self) -> bytes:
            return b"{malformed-json"

    def fake_urlopen(request: Any, timeout: float) -> Any:
        if isinstance(failure, Exception):
            raise failure
        return _Response()

    monkeypatch.setattr("protein3d.ingestion.uniprot_resolution.urlopen", fake_urlopen)
    with pytest.raises(UniProtMappingError, match=message):
        UniProtIdMappingClient(max_retries=0).get_entry_metadata("P06493")


@pytest.mark.unit
def test_uniprotkb_metadata_client_rejects_missing_taxonomy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_request(
        url: str, *, data: bytes | None, timeout: float, retries: int
    ) -> tuple[Any, dict[str, str]]:
        return {"primaryAccession": "P06493", "organism": {}}, {}

    monkeypatch.setattr("protein3d.ingestion.uniprot_resolution._request_json", fake_request)
    with pytest.raises(UniProtMappingError, match="lacks a valid primary accession or taxon ID"):
        UniProtIdMappingClient().get_entry_metadata("P06493")


@pytest.mark.unit
def test_duplicate_string_targets_share_one_metadata_lookup() -> None:
    from protein3d.ingestion.uniprot_resolution import _normalize_mapping_targets

    client = _FakeMappingClient({}, set(), "fresh-release")
    client.metadata["P06493"] = {
        "primaryAccession": "P06493",
        "organism": {"taxonId": 9606},
    }
    normalized, lookup_count = _normalize_mapping_targets(
        {"A0A024QZ33": ["P06493"], "A0A024QZ42": ["P06493"]},
        client=cast(UniProtIdMappingClient, client),
        retrieved_at="2026-12-02T10:00:00+00:00",
    )
    assert lookup_count == 1
    assert client.metadata_calls == ["P06493"]
    assert len(normalized["A0A024QZ33"]) == 1
    assert len(normalized["A0A024QZ42"]) == 1


@pytest.mark.unit
def test_string_target_is_enriched_and_classified_only_after_taxonomy_lookup(
    tmp_path: Path,
) -> None:
    accession = "A0A024QZ33"
    session = _FakeSession(accession)
    session.candidate_query = True
    client = _FakeMappingClient({accession: ["P06493"]}, set(), "fresh-release")
    client.metadata["P06493"] = {
        "primaryAccession": "P06493",
        "organism": {"taxonId": 9606},
        "entryType": "UniProtKB reviewed (Swiss-Prot)",
    }

    summary = run_accession_resolution(
        cast(Session, session),
        Settings(uniprot_taxonomy_id=9606),
        cache_dir=tmp_path,
        refresh_cache=True,
        client=cast(UniProtIdMappingClient, client),
    )

    assert summary.resolved == 1
    assert summary.metadata_lookups == 1
    assert client.metadata_calls == ["P06493"]
    evidence = json.loads(session.added[0].mapping_evidence)
    assert evidence["candidate_records"][0]["primaryAccession"] == "P06493"
    assert evidence["candidate_records"][0]["raw_target"] == "P06493"
    assert evidence["candidate_records"][0]["metadata_source"] == "uniprotkb_rest"


@pytest.mark.unit
def test_object_target_without_taxonomy_uses_uniprotkb_metadata(tmp_path: Path) -> None:
    accession = "A0A024QZ33"
    session = _FakeSession(accession)
    session.candidate_query = True
    client = _FakeMappingClient(
        {accession: [{"id": "P06493", "uniProtkbId": "KIN1_HUMAN"}]},
        set(),
        "fresh-release",
    )
    client.metadata["P06493"] = {
        "primaryAccession": "P06493",
        "organism": {"taxonId": 9606},
        "entryType": "UniProtKB reviewed (Swiss-Prot)",
    }

    summary = run_accession_resolution(
        cast(Session, session),
        Settings(uniprot_taxonomy_id=9606),
        cache_dir=tmp_path,
        refresh_cache=True,
        client=cast(UniProtIdMappingClient, client),
    )

    assert summary.resolved == 1
    assert client.metadata_calls == ["P06493"]


@pytest.mark.unit
def test_object_target_with_verified_taxonomy_uses_fast_path(tmp_path: Path) -> None:
    accession = "A0A024QZ33"
    session = _FakeSession(accession)
    session.candidate_query = True
    client = _FakeMappingClient(
        {
            accession: [
                {
                    "primaryAccession": "P06493",
                    "organism": {"taxonId": 9606},
                    "entryType": "UniProtKB reviewed (Swiss-Prot)",
                }
            ]
        },
        set(),
        "fresh-release",
    )

    summary = run_accession_resolution(
        cast(Session, session),
        Settings(uniprot_taxonomy_id=9606),
        cache_dir=tmp_path,
        refresh_cache=True,
        client=cast(UniProtIdMappingClient, client),
    )

    assert summary.resolved == 1
    assert summary.metadata_lookups == 0
    assert client.metadata_calls == []


@pytest.mark.unit
def test_duplicate_targets_collapse_to_one_candidate(tmp_path: Path) -> None:
    accession = "A0A024QZ33"
    session = _FakeSession(accession)
    session.candidate_query = True
    client = _FakeMappingClient(
        {accession: ["P06493", "P06493"]},
        set(),
        "fresh-release",
    )
    client.metadata["P06493"] = {
        "primaryAccession": "P06493",
        "organism": {"taxonId": 9606},
    }

    summary = run_accession_resolution(
        cast(Session, session),
        Settings(uniprot_taxonomy_id=9606),
        cache_dir=tmp_path,
        refresh_cache=True,
        client=cast(UniProtIdMappingClient, client),
    )

    assert summary.resolved == 1
    assert summary.metadata_lookups == 1
    assert client.metadata_calls == ["P06493"]


@pytest.mark.unit
def test_multiple_verified_candidates_remain_ambiguous(tmp_path: Path) -> None:
    accession = "A0A024QZ33"
    session = _FakeSession(accession)
    client = _FakeMappingClient(
        {accession: ["P06493", "Q9Y6K9"]},
        set(),
        "fresh-release",
    )
    client.metadata["P06493"] = {
        "primaryAccession": "P06493",
        "organism": {"taxonId": 9606},
    }
    client.metadata["Q9Y6K9"] = {
        "primaryAccession": "Q9Y6K9",
        "organism": {"taxonId": 9606},
    }

    summary = run_accession_resolution(
        cast(Session, session),
        Settings(uniprot_taxonomy_id=9606),
        cache_dir=tmp_path,
        refresh_cache=True,
        client=cast(UniProtIdMappingClient, client),
    )

    assert summary.ambiguous == 1
    evidence = json.loads(session.added[0].mapping_evidence)
    assert evidence["reason"] == "multiple_current_candidates"
    assert evidence["candidates"] == ["P06493", "Q9Y6K9"]


@pytest.mark.unit
def test_non_human_target_is_rejected_by_taxonomy_policy(tmp_path: Path) -> None:
    accession = "A0A024QZ33"
    session = _FakeSession(accession)
    client = _FakeMappingClient({accession: ["P06493"]}, set(), "fresh-release")
    client.metadata["P06493"] = {
        "primaryAccession": "P06493",
        "organism": {"taxonId": 10090},
        "entryType": "UniProtKB reviewed (Swiss-Prot)",
    }

    summary = run_accession_resolution(
        cast(Session, session),
        Settings(uniprot_taxonomy_id=9606),
        cache_dir=tmp_path,
        refresh_cache=True,
        client=cast(UniProtIdMappingClient, client),
    )

    assert summary.unresolved == 1
    assert session.added[0].mapping_evidence
    evidence = json.loads(session.added[0].mapping_evidence)
    assert evidence["reason"] == "target_taxonomy_mismatch"


@pytest.mark.unit
def test_string_target_metadata_failure_aborts_before_database_writes(
    tmp_path: Path,
) -> None:
    accession = "A0A024QZ33"
    session = _FakeSession(accession)
    client = _FakeMappingClient({accession: ["P06493"]}, set(), "fresh-release")
    active_cache = _cache_path(tmp_path, [accession])
    previous_snapshot = _cache_payload([accession])
    _atomic_write_json(active_cache, previous_snapshot)

    with pytest.raises(UniProtMappingError, match="missing test metadata"):
        run_accession_resolution(
            cast(Session, session),
            Settings(uniprot_taxonomy_id=9606),
            cache_dir=tmp_path,
            refresh_cache=True,
            client=cast(UniProtIdMappingClient, client),
        )

    assert session.added == []
    assert json.loads(active_cache.read_text(encoding="utf-8")) == previous_snapshot
    sidecars = list(tmp_path.glob("*.failed-*.json"))
    assert len(sidecars) == 1
    failure = json.loads(sidecars[0].read_text(encoding="utf-8"))
    assert failure["failure"]["kind"] == "target_metadata_lookup_failed"
    assert failure["results"] == {accession: ["P06493"]}


@pytest.mark.unit
def test_default_cache_read_uses_only_valid_matching_snapshot(tmp_path: Path) -> None:
    accessions = ["A0A024QZ33", "A0A024QZ42"]
    payload = {
        "cache_schema_version": 3,
        "accessions": accessions,
        "source_version": "2026_04",
        "retrieved_at": "2026-12-02T10:00:00+00:00",
        "job_id": "job-123",
        "results": {},
        "normalized_results": {},
        "metadata_lookups": 0,
        "failed_ids": [],
        "no_result_ids": accessions,
    }
    path = tmp_path / "snapshot.json"
    _atomic_write_json(path, payload)
    assert _load_cache_snapshot(path, accessions, refresh_cache=False) == payload
    assert _load_cache_snapshot(path, accessions, refresh_cache=True) is None
    assert _load_cache_snapshot(path, accessions[:1], refresh_cache=False) is None


@pytest.mark.unit
def test_failed_atomic_replace_keeps_previous_cache_snapshot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "snapshot.json"
    target.write_text('{"old": true}', encoding="utf-8")

    def fail_replace(self: Path, target_path: Path) -> Path:
        raise OSError("simulated replace failure")

    monkeypatch.setattr("pathlib.Path.replace", fail_replace)
    with pytest.raises(OSError, match="simulated replace failure"):
        _atomic_write_json(target, {"new": True})
    assert json.loads(target.read_text(encoding="utf-8")) == {"old": True}
    assert list(tmp_path.iterdir()) == [target]


@pytest.mark.unit
def test_failed_refresh_writes_sidecar_and_preserves_active_cache(tmp_path: Path) -> None:
    target = tmp_path / "snapshot.json"
    previous = {"cache_schema_version": 3, "source_version": "previous"}
    target.write_text(json.dumps(previous), encoding="utf-8")
    failure = {
        "job_id": "failed-job-123",
        "failed_ids": ["A0A024QZ33"],
    }
    evidence_path = _store_mapping_snapshot(target, failure)
    assert evidence_path != target
    assert target.read_text(encoding="utf-8") == json.dumps(previous)
    assert json.loads(evidence_path.read_text(encoding="utf-8")) == failure


class _FakeSession:
    def __init__(self, accession: str) -> None:
        protein_id = "00000000-0000-0000-0000-000000000001"
        original_mapping = SimpleNamespace(source_id=accession, protein_id=protein_id)
        protein = SimpleNamespace(
            protein_id=protein_id,
            canonical_accession=accession,
            organism_id="9606",
        )
        self.original_rows = [(original_mapping, protein)]
        self.added: list[Any] = []
        self._scalars_calls = 0
        self.candidate_query = False

    def execute(self, statement: Any) -> Any:
        return SimpleNamespace(all=lambda: self.original_rows)

    def scalar(self, statement: Any) -> Any:
        return None

    def add(self, row: Any) -> None:
        self.added.append(row)

    def flush(self) -> None:
        return None

    def scalars(self, statement: Any) -> Any:
        self._scalars_calls += 1
        rows = [] if self._scalars_calls == 1 and self.candidate_query else self.added
        return SimpleNamespace(all=lambda: rows)


class _FakeMappingClient:
    def __init__(
        self,
        grouped: dict[str, list[Any]],
        failed_ids: set[str],
        source_version: str,
    ) -> None:
        self.grouped = grouped
        self.failed_ids = failed_ids
        self.source_version = source_version
        self.last_job_id = "fresh-job-123"
        self.calls = 0
        self.metadata: dict[str, dict[str, Any]] = {}
        self.metadata_calls: list[str] = []

    def get_entry_metadata(self, accession: str) -> dict[str, Any]:
        self.metadata_calls.append(accession)
        if accession not in self.metadata:
            raise UniProtMappingError(f"missing test metadata for {accession}")
        return self.metadata[accession]

    def map_accessions(self, accessions: list[str]) -> tuple[dict[str, list[Any]], set[str], str]:
        self.calls += 1
        return self.grouped, self.failed_ids, self.source_version


def _cache_payload(accessions: list[str]) -> dict[str, Any]:
    return {
        "cache_schema_version": 3,
        "accessions": accessions,
        "source_version": "cached-release",
        "retrieved_at": "2026-12-02T10:00:00+00:00",
        "job_id": "cached-job",
        "results": {},
        "normalized_results": {},
        "metadata_lookups": 0,
        "failed_ids": [],
        "no_result_ids": accessions,
    }


@pytest.mark.unit
def test_resolution_uses_valid_cache_without_calling_api(tmp_path: Path) -> None:
    accession = "A0A024QZ33"
    path = _cache_path(tmp_path, [accession])
    _atomic_write_json(path, _cache_payload([accession]))
    session = _FakeSession(accession)
    client = _FakeMappingClient({}, set(), "unused")

    summary = run_accession_resolution(
        cast(Session, session),
        Settings(uniprot_taxonomy_id=9606),
        cache_dir=tmp_path,
        client=cast(UniProtIdMappingClient, client),
    )

    assert client.calls == 0
    assert summary.cache_source == "cache"
    assert summary.cache_hits == 1
    assert summary.unresolved == 1
    assert session.added[0].mapping_status == "unresolved"


@pytest.mark.unit
def test_cache_hit_reuses_normalized_string_target_without_network_lookup(
    tmp_path: Path,
) -> None:
    accession = "A0A024QZ33"
    path = _cache_path(tmp_path, [accession])
    payload = _cache_payload([accession])
    payload["results"] = {accession: ["P06493"]}
    payload["normalized_results"] = {
        accession: [
            {
                "primaryAccession": "P06493",
                "organism": {"taxonId": 9606},
                "entryType": "UniProtKB reviewed (Swiss-Prot)",
                "target_accession": "P06493",
                "raw_target": "P06493",
                "metadata_source": "uniprotkb_rest",
                "metadata_retrieved_at": "2026-12-02T10:00:00+00:00",
                "metadata_outcome": "verified",
            }
        ]
    }
    payload["metadata_lookups"] = 1
    payload["no_result_ids"] = []
    _atomic_write_json(path, payload)
    session = _FakeSession(accession)
    session.candidate_query = True
    client = _FakeMappingClient({}, set(), "unused")

    summary = run_accession_resolution(
        cast(Session, session),
        Settings(uniprot_taxonomy_id=9606),
        cache_dir=tmp_path,
        client=cast(UniProtIdMappingClient, client),
    )

    assert summary.cache_source == "cache"
    assert summary.metadata_lookups == 1
    assert client.calls == 0
    assert client.metadata_calls == []
    assert summary.resolved == 1


@pytest.mark.unit
def test_refresh_bypasses_cache_and_replaces_snapshot_after_success(tmp_path: Path) -> None:
    accession = "A0A024QZ33"
    path = _cache_path(tmp_path, [accession])
    _atomic_write_json(path, _cache_payload([accession]))
    session = _FakeSession(accession)
    session.candidate_query = True
    client = _FakeMappingClient(
        {accession: [{"primaryAccession": "P06493", "organism": {"taxonId": 9606}}]},
        set(),
        "fresh-release",
    )

    summary = run_accession_resolution(
        cast(Session, session),
        Settings(uniprot_taxonomy_id=9606),
        cache_dir=tmp_path,
        refresh_cache=True,
        client=cast(UniProtIdMappingClient, client),
    )

    refreshed = json.loads(path.read_text(encoding="utf-8"))
    assert client.calls == 1
    assert summary.cache_source == "live"
    assert summary.job_id == "fresh-job-123"
    assert summary.resolved == 1
    assert refreshed["source_version"] == "fresh-release"
    assert session.added[0].protein_id == session.original_rows[0][1].protein_id


@pytest.mark.unit
def test_failed_refresh_preserves_previous_cache_and_does_not_write_rows(tmp_path: Path) -> None:
    accession = "A0A024QZ33"
    path = _cache_path(tmp_path, [accession])
    previous = _cache_payload([accession])
    _atomic_write_json(path, previous)
    session = _FakeSession(accession)
    client = _FakeMappingClient({}, {accession}, "failed-release")

    with pytest.raises(UniProtMappingError, match="no database rows were written"):
        run_accession_resolution(
            cast(Session, session),
            Settings(uniprot_taxonomy_id=9606),
            cache_dir=tmp_path,
            refresh_cache=True,
            client=cast(UniProtIdMappingClient, client),
        )

    assert client.calls == 1
    assert session.added == []
    assert json.loads(path.read_text(encoding="utf-8")) == previous
    assert list(tmp_path.glob("*.failed-*.json"))
