# ruff: noqa: I001
"""Authoritative UniProt accession lifecycle resolution (PP-15).

The resolver only accepts one-to-one UniProtKB redirects to a current entry in the
requested taxonomy. It never infers identity from gene names or STRING aliases.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, NotRequired, TypedDict
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from sqlalchemy import select
from sqlalchemy.orm import Session

from protein3d.config import Settings
from protein3d.metadata.models import Protein, ProteinIdMapping


MAX_IDS_PER_JOB = 100_000
SOURCE = "uniprot_secondary"
FROM_DATABASE = "UniProtKB_AC-ID"
TO_DATABASE = "UniProtKB"


class UniProtMappingError(RuntimeError):
    """UniProt ID Mapping API or response-contract failure."""


class UniProtMetadataError(UniProtMappingError):
    """UniProtKB target metadata could not be retrieved or validated."""


@dataclass(frozen=True, slots=True)
class AccessionResolution:
    original_accession: str
    canonical_accession: str | None
    status: str
    reason: str
    candidates: tuple[str, ...]
    taxonomy_id: int
    source_version: str
    retrieved_at: str


@dataclass(frozen=True, slots=True)
class ResolutionSummary:
    input_count: int
    resolved: int
    unchanged: int
    ambiguous: int
    unresolved: int
    mapping_rows_inserted: int
    mapping_rows_updated: int
    cache_hits: int
    source_version: str
    cache_source: str
    job_id: str | None
    metadata_lookups: int


class NormalizedTarget(TypedDict):
    primaryAccession: str
    organism: dict[str, int]
    target_accession: str
    raw_target: str | dict[str, Any]
    metadata_source: Literal["idmapping", "uniprotkb_rest"]
    metadata_retrieved_at: str
    metadata_outcome: Literal["verified"]
    entryType: NotRequired[str | None]


def _request_json(
    url: str, *, data: bytes | None, timeout: float, retries: int
) -> tuple[Any, dict[str, str]]:
    last_error: Exception | None = None
    for attempt in range(retries + 1):
        request = Request(
            url,
            data=data,
            headers={
                "Accept": "application/json",
                "Content-Type": (
                    "application/x-www-form-urlencoded" if data is not None else "application/json"
                ),
                "User-Agent": "protein3d-ppi/0.1 (+https://github.com/kakashianh/labs)",
            },
            method="POST" if data is not None else "GET",
        )
        try:
            with urlopen(request, timeout=timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
                headers = {key.lower(): value for key, value in response.headers.items()}
                return payload, headers
        except HTTPError as exc:
            if exc.code not in (429, 500, 502, 503, 504) or attempt >= retries:
                raise UniProtMappingError(f"UniProt REST API HTTP {exc.code}") from exc
            retry_after = exc.headers.get("Retry-After")
            delay = (
                min(float(retry_after), 60.0)
                if retry_after and retry_after.isdigit()
                else min(2**attempt, 30)
            )
            time.sleep(delay)
            last_error = exc
        except (URLError, TimeoutError, json.JSONDecodeError) as exc:
            if attempt >= retries:
                raise UniProtMappingError("UniProt REST request failed after retries") from exc
            time.sleep(min(2**attempt, 30))
            last_error = exc
    raise UniProtMappingError("UniProt REST request exhausted retries") from last_error


class UniProtIdMappingClient:
    """Submit, poll, and retrieve bounded UniProt ID Mapping jobs."""

    def __init__(
        self,
        base_url: str = "https://rest.uniprot.org",
        *,
        timeout_seconds: float = 30.0,
        max_retries: int = 3,
        poll_interval_seconds: float = 3.0,
        max_polls: int = 120,
    ) -> None:
        if timeout_seconds <= 0 or max_retries < 0 or poll_interval_seconds < 0 or max_polls < 1:
            raise ValueError("Invalid UniProt ID Mapping client limits")
        if not base_url.startswith("https://"):
            raise ValueError("UniProt API must use HTTPS")
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout_seconds
        self.retries = max_retries
        self.poll_interval = poll_interval_seconds
        self.max_polls = max_polls
        self.last_job_id: str | None = None

    def map_accessions(self, accessions: list[str]) -> tuple[dict[str, list[Any]], set[str], str]:
        unique = sorted(set(accessions))
        if not unique:
            return {}, set(), "unknown"
        if len(unique) > MAX_IDS_PER_JOB:
            raise ValueError(f"UniProt ID Mapping accepts at most {MAX_IDS_PER_JOB} IDs per job")
        if any(not re.fullmatch(r"[A-Z0-9]{6,10}", item) for item in unique):
            raise ValueError(
                "Only canonical UniProt accession syntax is accepted; isoforms are excluded"
            )
        payload, _ = _request_json(
            f"{self.base_url}/idmapping/run",
            data=urlencode(
                {"from": FROM_DATABASE, "to": TO_DATABASE, "ids": ",".join(unique)}
            ).encode(),
            timeout=self.timeout,
            retries=self.retries,
        )
        job_id = payload.get("jobId") if isinstance(payload, dict) else None
        if not isinstance(job_id, str) or not job_id:
            raise UniProtMappingError("UniProt ID Mapping submit response has no jobId")
        self.last_job_id = job_id
        status_payload: Any = None
        for poll in range(self.max_polls):
            status_payload, _ = _request_json(
                f"{self.base_url}/idmapping/status/{job_id}",
                data=None,
                timeout=self.timeout,
                retries=self.retries,
            )
            if not isinstance(status_payload, dict):
                raise UniProtMappingError("Invalid UniProt ID Mapping status response")
            state = status_payload.get("jobStatus")
            if state == "FINISHED" or "results" in status_payload or "failedIds" in status_payload:
                break
            if state in {"ERROR", "FAILED"}:
                raise UniProtMappingError(f"UniProt ID Mapping job failed: {status_payload}")
            if poll + 1 < self.max_polls:
                time.sleep(self.poll_interval)
        else:
            raise UniProtMappingError(f"UniProt ID Mapping job {job_id} did not finish in time")

        results_query = urlencode({"format": "json", "size": "500"})
        results_url = f"{self.base_url}/idmapping/results/{job_id}?{results_query}"
        results: list[dict[str, Any]] = []
        visited: set[str] = set()
        headers: dict[str, str] = {}
        while results_url:
            if results_url in visited:
                raise UniProtMappingError("UniProt ID Mapping returned repeated pagination URL")
            visited.add(results_url)
            page, headers = _request_json(
                results_url, data=None, timeout=self.timeout, retries=self.retries
            )
            if not isinstance(page, dict) or not isinstance(page.get("results"), list):
                raise UniProtMappingError(
                    "Invalid or incomplete UniProt ID Mapping results payload"
                )
            if any(not isinstance(item, dict) for item in page["results"]):
                raise UniProtMappingError("UniProt ID Mapping results contain a malformed record")
            results.extend(page["results"])
            link = headers.get("link", "")
            match = re.search(r'<([^>]+)>;\s*rel="next"', link)
            results_url = match.group(1) if match else ""
        grouped: dict[str, list[Any]] = {}
        requested = set(unique)
        for item in results:
            source_id = item.get("from")
            target = item.get("to")
            if not isinstance(source_id, str) or source_id not in requested:
                raise UniProtMappingError(
                    "UniProt ID Mapping returned a result for an unrequested source accession"
                )
            if isinstance(target, str):
                if not target.strip():
                    raise UniProtMappingError("UniProt ID Mapping returned an empty string target")
            elif not isinstance(target, dict):
                raise UniProtMappingError("UniProt ID Mapping returned an unsupported target shape")
            grouped.setdefault(source_id, []).append(target)
        failed = status_payload.get("failedIds", [])
        if not isinstance(failed, list) or any(not isinstance(value, str) for value in failed):
            raise UniProtMappingError("UniProt ID Mapping returned malformed failedIds")
        failed_ids = set(failed)
        if not failed_ids.issubset(set(unique)):
            raise UniProtMappingError(
                "UniProt ID Mapping failedIds contains an unrequested accession"
            )
        release = headers.get("x-uniprot-release") or "api-unversioned"
        return grouped, failed_ids, release

    def get_entry_metadata(self, accession: str) -> dict[str, Any]:
        """Fetch authoritative primary accession and organism metadata for one target."""
        if not re.fullmatch(r"[A-Z0-9]{6,10}", accession):
            raise UniProtMappingError(f"Invalid UniProt target accession: {accession!r}")
        payload, _ = _request_json(
            f"{self.base_url}/uniprotkb/{quote(accession, safe='')}.json",
            data=None,
            timeout=self.timeout,
            retries=self.retries,
        )
        if not isinstance(payload, dict):
            raise UniProtMappingError(
                f"UniProtKB metadata response for {accession} is not an object"
            )
        primary = payload.get("primaryAccession")
        organism = payload.get("organism")
        taxon = organism.get("taxonId") if isinstance(organism, dict) else None
        if (
            not isinstance(primary, str)
            or not re.fullmatch(r"[A-Z0-9]{6,10}", primary)
            or not isinstance(taxon, int)
            or isinstance(taxon, bool)
        ):
            raise UniProtMappingError(
                f"UniProtKB metadata for {accession} lacks a valid primary accession or taxon ID"
            )
        return {
            "primaryAccession": primary,
            "organism": {"taxonId": taxon},
            "entryType": payload.get("entryType"),
        }


def _normalize_mapping_targets(
    grouped: dict[str, list[Any]],
    *,
    client: UniProtIdMappingClient,
    retrieved_at: str,
) -> tuple[dict[str, list[NormalizedTarget]], int]:
    """Normalize raw string/object targets and verify taxonomy metadata."""
    normalized: dict[str, list[NormalizedTarget]] = {}
    metadata_cache: dict[str, tuple[dict[str, Any], str]] = {}
    lookup_count = 0

    for source_id, raw_targets in grouped.items():
        normalized_targets: list[NormalizedTarget] = []
        for raw_target in raw_targets:
            if isinstance(raw_target, str):
                target_accession = raw_target.strip()
                object_target: dict[str, Any] = {}
            elif isinstance(raw_target, dict):
                object_target = raw_target
                raw_accession = (
                    raw_target.get("primaryAccession")
                    or raw_target.get("id")
                    or raw_target.get("uniProtkbId")
                )
                target_accession = (
                    raw_accession.strip() if isinstance(raw_accession, str) else ""
                )
            else:
                raise UniProtMappingError(
                    f"Unsupported target type for source accession {source_id}"
                )

            if not re.fullmatch(r"[A-Z0-9]{6,10}", target_accession):
                raise UniProtMappingError(
                    f"UniProt ID Mapping returned an invalid target accession for {source_id}"
                )

            organism = object_target.get("organism")
            taxon = organism.get("taxonId") if isinstance(organism, dict) else None
            primary = object_target.get("primaryAccession")
            if (
                isinstance(primary, str)
                and re.fullmatch(r"[A-Z0-9]{6,10}", primary)
                and isinstance(taxon, int)
                and not isinstance(taxon, bool)
            ):
                metadata = {
                    "primaryAccession": primary,
                    "organism": {"taxonId": taxon},
                    "entryType": object_target.get("entryType"),
                }
                metadata_timestamp = retrieved_at
                metadata_source: Literal["idmapping", "uniprotkb_rest"] = "idmapping"
            else:
                if target_accession not in metadata_cache:
                    try:
                        metadata = client.get_entry_metadata(target_accession)
                    except UniProtMappingError as exc:
                        raise UniProtMetadataError(
                            f"UniProtKB metadata lookup failed for {target_accession}: {exc}"
                        ) from exc
                    metadata_cache[target_accession] = (
                        metadata,
                        datetime.now(UTC).isoformat(),
                    )
                    lookup_count += 1
                metadata, metadata_timestamp = metadata_cache[target_accession]
                metadata_source = "uniprotkb_rest"

            normalized_targets.append(
                {
                    "primaryAccession": metadata["primaryAccession"],
                    "organism": metadata["organism"],
                    "entryType": metadata.get("entryType"),
                    "target_accession": target_accession,
                    "raw_target": raw_target,
                    "metadata_source": metadata_source,
                    "metadata_retrieved_at": metadata_timestamp,
                    "metadata_outcome": "verified",
                }
            )
        if normalized_targets:
            normalized[source_id] = normalized_targets
    return normalized, lookup_count


def classify_resolution(
    original: str,
    targets: list[dict[str, Any]],
    *,
    taxonomy_id: int,
    source_version: str,
    retrieved_at: str,
) -> AccessionResolution:
    """Apply strict cardinality and target organism policy to one source accession."""
    candidates: set[str] = set()
    invalid_taxonomy = False
    for target in targets:
        accession = target.get("primaryAccession") or target.get("uniProtkbId") or target.get("id")
        if not isinstance(accession, str) or not re.fullmatch(r"[A-Z0-9]{6,10}", accession):
            continue
        organism = target.get("organism")
        taxon = organism.get("taxonId") if isinstance(organism, dict) else None
        if taxon is not None and taxon != taxonomy_id:
            invalid_taxonomy = True
            continue
        if taxon is None:
            # Do not accept a mapping whose target response cannot establish taxonomy.
            continue
        candidates.add(accession)
    ordered = tuple(sorted(candidates))
    if len(ordered) == 1:
        canonical = ordered[0]
        return AccessionResolution(
            original,
            canonical,
            "resolved" if canonical == original else "merged",
            (
                "current_primary_accession"
                if canonical == original
                else "single_current_replacement"
            ),
            ordered,
            taxonomy_id,
            source_version,
            retrieved_at,
        )
    if len(ordered) > 1:
        return AccessionResolution(
            original,
            None,
            "ambiguous",
            "multiple_current_candidates",
            ordered,
            taxonomy_id,
            source_version,
            retrieved_at,
        )
    return AccessionResolution(
        original,
        None,
        "unresolved",
        (
            "target_taxonomy_mismatch"
            if invalid_taxonomy
            else "unmapped_or_deleted_without_verified_replacement"
        ),
        (),
        taxonomy_id,
        source_version,
        retrieved_at,
    )


def _chunk_accessions(
    accessions: list[str],
    *,
    sample_limit: int | None,
    chunk_size: int | None,
    chunk_index: int | None,
) -> list[str]:
    """Select a deterministic cohort prefix and optional zero-based chunk."""
    if sample_limit is not None and sample_limit < 1:
        raise ValueError("sample_limit must be positive")
    if chunk_size is None and chunk_index is not None:
        raise ValueError("chunk_index requires chunk_size")
    if chunk_size is not None and chunk_size < 1:
        raise ValueError("chunk_size must be positive")
    if chunk_index is not None and chunk_index < 0:
        raise ValueError("chunk_index must be non-negative")
    selected = sorted(accessions)
    if sample_limit is not None:
        selected = selected[:sample_limit]
    if chunk_size is not None:
        index = 0 if chunk_index is None else chunk_index
        start = index * chunk_size
        selected = selected[start : start + chunk_size]
    return selected


def _cross_chunk_candidate_owners(rows: Sequence[ProteinIdMapping]) -> dict[str, set[str]]:
    """Return candidate accession owners from persisted resolution evidence."""
    owners: dict[str, set[str]] = {}
    for mapping in rows:
        try:
            evidence_payload = json.loads(mapping.mapping_evidence or "{}")
        except json.JSONDecodeError:
            continue
        raw_candidates = evidence_payload.get("candidates", [])
        candidates = (
            {
                item
                for item in raw_candidates
                if isinstance(item, str) and re.fullmatch(r"[A-Z0-9]{6,10}", item)
            }
            if isinstance(raw_candidates, list)
            else set()
        )
        for candidate in candidates:
            owners.setdefault(candidate, set()).add(mapping.source_id)
    return owners


def _cache_path(cache_dir: Path, accessions: list[str]) -> Path:
    # Daily snapshots keep same-day retries deterministic while allowing a new
    # source observation on a later day when the API has no published release ID.
    key_material = "uniprot-idmapping-api-v1\n" + datetime.now(UTC).date().isoformat()
    key_material += "\n" + "\n".join(sorted(set(accessions)))
    key = hashlib.sha256(key_material.encode()).hexdigest()
    return cache_dir / f"{key}.json"


def _validate_mapping_payload(payload: Any, accessions: list[str]) -> bool:
    """Validate cache/API snapshot shape and its complete outcome partition."""
    if not isinstance(payload, dict) or payload.get("cache_schema_version") != 3:
        return False
    if payload.get("accessions") != accessions:
        return False
    if not isinstance(payload.get("source_version"), str) or not payload["source_version"]:
        return False
    if not isinstance(payload.get("retrieved_at"), str) or not payload["retrieved_at"]:
        return False
    if not isinstance(payload.get("job_id"), str) or not payload["job_id"]:
        return False
    results = payload.get("results")
    normalized_results = payload.get("normalized_results")
    failed_ids = payload.get("failed_ids")
    no_result_ids = payload.get("no_result_ids")
    metadata_lookups = payload.get("metadata_lookups")
    if (
        not isinstance(results, dict)
        or not isinstance(normalized_results, dict)
        or not isinstance(failed_ids, list)
        or not isinstance(no_result_ids, list)
        or not isinstance(metadata_lookups, int)
        or isinstance(metadata_lookups, bool)
        or metadata_lookups < 0
    ):
        return False
    if any(
        key not in accessions
        or not isinstance(value, list)
        or any(not isinstance(item, (str, dict)) for item in value)
        for key, value in results.items()
    ):
        return False
    if set(normalized_results) != set(results):
        return False
    for values in normalized_results.values():
        if not isinstance(values, list):
            return False
        for item in values:
            if (
                not isinstance(item, dict)
                or not isinstance(item.get("primaryAccession"), str)
                or not re.fullmatch(r"[A-Z0-9]{6,10}", item["primaryAccession"])
                or not isinstance(item.get("organism"), dict)
                or not isinstance(item["organism"].get("taxonId"), int)
                or isinstance(item["organism"].get("taxonId"), bool)
                or item.get("metadata_source") not in {"idmapping", "uniprotkb_rest"}
                or not isinstance(item.get("target_accession"), str)
                or not re.fullmatch(r"[A-Z0-9]{6,10}", item["target_accession"])
                or not isinstance(item.get("raw_target"), (str, dict))
                or not isinstance(item.get("metadata_retrieved_at"), str)
                or item.get("metadata_outcome") != "verified"
            ):
                return False
    for source_id, raw_targets in results.items():
        normalized_targets = normalized_results[source_id]
        if len(raw_targets) != len(normalized_targets):
            return False
        if any(
            normalized.get("raw_target") != raw
            for raw, normalized in zip(raw_targets, normalized_targets, strict=True)
        ):
            return False
    if any(
        not isinstance(item, str) or item not in accessions for item in failed_ids + no_result_ids
    ):
        return False
    result_ids = set(results)
    failed_set, no_result_set = set(failed_ids), set(no_result_ids)
    overlap_count = sum(
        bool(left & right)
        for left, right in (
            (result_ids, failed_set),
            (result_ids, no_result_set),
            (failed_set, no_result_set),
        )
    )
    return (
        len(failed_ids) == len(failed_set)
        and len(no_result_ids) == len(no_result_set)
        and overlap_count == 0
        and result_ids | failed_set | no_result_set == set(accessions)
    )


def _load_cache_snapshot(
    path: Path, accessions: list[str], *, refresh_cache: bool
) -> dict[str, Any] | None:
    """Return only a complete matching cache snapshot; refresh always bypasses it."""
    if refresh_cache or not path.exists():
        return None
    try:
        cached = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None
    return cached if _validate_mapping_payload(cached, accessions) else None


def _ensure_no_failed_ids(payload: dict[str, Any]) -> None:
    """Stop before persistence when UniProt explicitly reports failed source IDs."""
    failed_ids = set(payload["failed_ids"])
    if failed_ids:
        failed_list = ", ".join(sorted(failed_ids))
        raise UniProtMappingError(
            "UniProt ID Mapping service reported failedIds for this chunk; "
            f"no database rows were written: {failed_list}. Retry with --refresh-cache."
        )


def _store_mapping_snapshot(path: Path, payload: dict[str, Any]) -> Path:
    """Store complete success as the active cache, failures as sidecar evidence."""
    if payload["failed_ids"] or payload.get("failure"):
        failure_key = hashlib.sha256(str(payload["job_id"]).encode()).hexdigest()[:12]
        path = path.with_name(f"{path.stem}.failed-{failure_key}.json")
    _atomic_write_json(path, payload)
    return path


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    """Atomically replace a cache snapshot after its payload is validated."""
    temporary = path.with_name(f".{path.name}.{time.time_ns()}.tmp")
    try:
        temporary.write_text(json.dumps(payload, sort_keys=True), encoding="utf-8")
        temporary.replace(path)
    finally:
        if temporary.exists():
            temporary.unlink()


def run_accession_resolution(
    session: Session,
    settings: Settings,
    *,
    cache_dir: Path = Path("data/cache/uniprot-idmapping"),
    sample_limit: int | None = None,
    chunk_size: int | None = None,
    chunk_index: int | None = None,
    refresh_cache: bool = False,
    client: UniProtIdMappingClient | None = None,
) -> ResolutionSummary:
    """Resolve original PP-12A accessions without changing their UUID or source mapping."""
    rows = session.execute(
        select(ProteinIdMapping, Protein)
        .join(Protein, Protein.protein_id == ProteinIdMapping.protein_id)
        .where(
            ProteinIdMapping.source == "uniprot",
            ProteinIdMapping.mapping_status == "resolved",
            Protein.organism_id == str(settings.uniprot_taxonomy_id),
        )
        .order_by(ProteinIdMapping.source_id)
    ).all()
    originals: dict[str, Protein] = {}
    for mapping, protein in rows:
        previous = originals.get(mapping.source_id)
        if previous is not None and previous.protein_id != protein.protein_id:
            raise UniProtMappingError(
                f"Original UniProt accession {mapping.source_id} is linked "
                "to multiple protein UUIDs"
            )
        originals[mapping.source_id] = protein
    accessions = _chunk_accessions(
        list(originals),
        sample_limit=sample_limit,
        chunk_size=chunk_size,
        chunk_index=chunk_index,
    )
    if not accessions:
        raise RuntimeError("No resolved UniProt source mappings found for the configured cohort")

    cache_dir.mkdir(parents=True, exist_ok=True)
    path = _cache_path(cache_dir, accessions)
    payload = _load_cache_snapshot(path, accessions, refresh_cache=refresh_cache)
    cache_hits = len(accessions) if payload is not None else 0

    if payload is None:
        api = client or UniProtIdMappingClient(
            settings.uniprot_api_base_url,
            timeout_seconds=settings.external_request_timeout_seconds,
            max_retries=settings.external_max_retries,
            poll_interval_seconds=settings.uniprot_mapping_poll_interval_seconds,
            max_polls=settings.uniprot_mapping_max_polls,
        )
        grouped, failed_ids, source_version = api.map_accessions(accessions)
        retrieved_at = datetime.now(UTC).isoformat()
        if source_version == "api-unversioned":
            source_version = f"api-snapshot:{retrieved_at[:10]}"
        if not isinstance(grouped, dict) or any(
            key not in accessions
            or not isinstance(value, list)
            or any(not isinstance(item, (str, dict)) for item in value)
            for key, value in grouped.items()
        ):
            raise UniProtMappingError("UniProt ID Mapping returned malformed grouped results")
        if not isinstance(failed_ids, set) or not failed_ids.issubset(set(accessions)):
            raise UniProtMappingError("UniProt ID Mapping returned invalid failedIds")
        no_result_ids = sorted(set(accessions) - set(grouped) - failed_ids)
        if failed_ids:
            failure_payload = {
                "cache_schema_version": 3,
                "accessions": accessions,
                "source_version": source_version,
                "retrieved_at": retrieved_at,
                "job_id": getattr(api, "last_job_id", None),
                "results": grouped,
                "normalized_results": {},
                "metadata_lookups": 0,
                "failed_ids": sorted(failed_ids),
                "no_result_ids": no_result_ids,
            }
            _store_mapping_snapshot(path, failure_payload)
            failed_list = ", ".join(sorted(failed_ids))
            raise UniProtMappingError(
                "UniProt ID Mapping service reported failedIds for this chunk; "
                f"no database rows were written: {failed_list}. Retry with --refresh-cache."
            )
        try:
            normalized_results, metadata_lookups = _normalize_mapping_targets(
                grouped,
                client=api,
                retrieved_at=retrieved_at,
            )
        except UniProtMappingError as exc:
            failure_payload = {
                "cache_schema_version": 3,
                "accessions": accessions,
                "source_version": source_version,
                "retrieved_at": retrieved_at,
                "job_id": getattr(api, "last_job_id", None),
                "results": grouped,
                "normalized_results": {},
                "metadata_lookups": 0,
                "failed_ids": [],
                "no_result_ids": no_result_ids,
                "failure": {
                    "kind": "target_metadata_lookup_failed",
                    "message": str(exc),
                },
            }
            _store_mapping_snapshot(path, failure_payload)
            raise
        payload = {
            "cache_schema_version": 3,
            "accessions": accessions,
            "source_version": source_version,
            "retrieved_at": retrieved_at,
            "job_id": getattr(api, "last_job_id", None),
            "results": grouped,
            "normalized_results": normalized_results,
            "metadata_lookups": metadata_lookups,
            "failed_ids": sorted(failed_ids),
            "no_result_ids": no_result_ids,
        }
        if not _validate_mapping_payload(payload, accessions):
            raise UniProtMappingError("UniProt ID Mapping response failed completeness validation")
        _store_mapping_snapshot(path, payload)

    if not _validate_mapping_payload(payload, accessions):
        raise UniProtMappingError("Cached UniProt ID Mapping snapshot is incomplete or malformed")
    failed_ids = set(payload["failed_ids"])
    if failed_ids:
        failed_list = ", ".join(sorted(failed_ids))
        raise UniProtMappingError(
            "UniProt ID Mapping service reported failedIds for this chunk; "
            f"no database rows were written: {failed_list}. Retry with --refresh-cache."
        )
    source_version = str(payload["source_version"])
    retrieved_at = str(payload["retrieved_at"])
    normalized_results = payload["normalized_results"]
    metadata_lookups = payload["metadata_lookups"]
    cache_source = "cache" if cache_hits else "live"
    job_id = payload["job_id"]
    prepared: list[tuple[str, Protein, AccessionResolution, str | None, list[dict[str, Any]]]] = []
    canonical_owners: dict[str, set[str]] = {}
    for original in accessions:
        targets = normalized_results.get(original, [])
        resolution = classify_resolution(
            original,
            targets,
            taxonomy_id=settings.uniprot_taxonomy_id,
            source_version=source_version,
            retrieved_at=retrieved_at,
        )
        protein = originals[original]
        canonical = resolution.canonical_accession
        if canonical is not None:
            candidates = session.scalars(
                select(Protein).where(Protein.canonical_accession == canonical)
            ).all()
            if len(candidates) > 1 or (
                len(candidates) == 1 and candidates[0].protein_id != protein.protein_id
            ):
                resolution = AccessionResolution(
                    original,
                    None,
                    "ambiguous",
                    "canonical_accession_conflicts_with_another_cohort_protein",
                    (canonical,),
                    settings.uniprot_taxonomy_id,
                    source_version,
                    retrieved_at,
                )
                canonical = None
            else:
                canonical_owners.setdefault(canonical, set()).add(original)
        prepared.append((original, protein, resolution, canonical, targets))

    # A many-to-one redirect inside the cohort is not accepted automatically.
    prepared = [
        (
            original,
            protein,
            AccessionResolution(
                original,
                None,
                "ambiguous",
                "multiple_original_accessions_share_canonical_target",
                (canonical,) if canonical else (),
                settings.uniprot_taxonomy_id,
                source_version,
                retrieved_at,
            )
            if canonical is not None and len(canonical_owners.get(canonical, set())) > 1
            else resolution,
            (
                None
                if canonical is not None and len(canonical_owners.get(canonical, set())) > 1
                else canonical
            ),
            targets,
        )
        for original, protein, resolution, canonical, targets in prepared
    ]

    counters = {"resolved": 0, "unchanged": 0, "ambiguous": 0, "unresolved": 0}
    inserted = updated = 0
    for original, protein, resolution, canonical, targets in prepared:
        row = session.scalar(
            select(ProteinIdMapping).where(
                ProteinIdMapping.source == SOURCE,
                ProteinIdMapping.source_id == original,
                ProteinIdMapping.source_version == source_version,
            )
        )
        evidence = json.dumps(
            {
                "authority": "UniProt ID Mapping",
                "job_policy": "one_to_one_current_primary_same_taxonomy",
                "reason": resolution.reason,
                "candidates": list(resolution.candidates),
                "candidate_records": targets,
                "reviewed_policy": (
                    "accept current reviewed and unreviewed UniProtKB entries; "
                    "preserve entryType evidence"
                ),
                "retrieved_at": retrieved_at,
                "taxonomy_id": settings.uniprot_taxonomy_id,
            },
            sort_keys=True,
        )
        resolved_protein_id = (
            protein.protein_id
            if canonical is not None and resolution.status in {"resolved", "merged"}
            else None
        )
        if row is None:
            session.add(
                ProteinIdMapping(
                    source=SOURCE,
                    source_id=original,
                    source_version=source_version,
                    protein_id=resolved_protein_id,
                    canonical_accession=canonical,
                    mapping_status=resolution.status,
                    mapping_evidence=evidence,
                )
            )
            inserted += 1
        elif (
            row.protein_id != resolved_protein_id
            or row.canonical_accession != canonical
            or row.mapping_status != resolution.status
            or row.mapping_evidence != evidence
        ):
            row.protein_id = resolved_protein_id
            row.canonical_accession = canonical
            row.mapping_status = resolution.status
            row.mapping_evidence = evidence
            updated += 1
        if resolution.status == "merged":
            counters["resolved"] += 1
        elif resolution.status == "resolved":
            counters["unchanged"] += 1
        elif resolution.status == "ambiguous":
            counters["ambiguous"] += 1
        else:
            counters["unresolved"] += 1
    session.flush()

    # Reconcile candidate ownership across every persisted chunk for this source
    # release. Candidate evidence is retained even when an earlier chunk was
    # already downgraded to ambiguous, making repeated chunk execution stable.
    persisted = session.scalars(
        select(ProteinIdMapping).where(
            ProteinIdMapping.source == SOURCE,
            ProteinIdMapping.source_version == source_version,
        )
    ).all()
    candidate_owners = _cross_chunk_candidate_owners(persisted)
    row_candidates: dict[str, set[str]] = {}
    for mapping in persisted:
        try:
            evidence_payload = json.loads(mapping.mapping_evidence or "{}")
        except json.JSONDecodeError:
            continue
        raw_candidates = evidence_payload.get("candidates", [])
        row_candidates[mapping.source_id] = (
            {item for item in raw_candidates if isinstance(item, str)}
            if isinstance(raw_candidates, list)
            else set()
        )
    colliding_candidates = {
        candidate for candidate, owners in candidate_owners.items() if len(owners) > 1
    }
    for mapping in persisted:
        collisions = sorted(row_candidates.get(mapping.source_id, set()) & colliding_candidates)
        if not collisions:
            continue
        try:
            evidence_payload = json.loads(mapping.mapping_evidence or "{}")
        except json.JSONDecodeError:
            evidence_payload = {}
        evidence_payload["reason"] = "multiple_original_accessions_share_canonical_target"
        evidence_payload["cross_chunk_collision_candidates"] = collisions
        evidence_payload["reconciled_at"] = datetime.now(UTC).isoformat()
        mapping.mapping_status = "ambiguous"
        mapping.protein_id = None
        mapping.canonical_accession = None
        mapping.mapping_evidence = json.dumps(evidence_payload, sort_keys=True)
    session.flush()

    # Report the persisted outcome for this chunk after cross-chunk reconciliation.
    chunk_rows = [row for row in persisted if row.source_id in set(accessions)]
    counters = {"resolved": 0, "unchanged": 0, "ambiguous": 0, "unresolved": 0}
    for mapping in chunk_rows:
        if mapping.mapping_status == "merged":
            counters["resolved"] += 1
        elif mapping.mapping_status == "resolved":
            counters["unchanged"] += 1
        elif mapping.mapping_status == "ambiguous":
            counters["ambiguous"] += 1
        else:
            counters["unresolved"] += 1
    return ResolutionSummary(
        input_count=len(accessions),
        resolved=counters["resolved"],
        unchanged=counters["unchanged"],
        ambiguous=counters["ambiguous"],
        unresolved=counters["unresolved"],
        mapping_rows_inserted=inserted,
        mapping_rows_updated=updated,
        cache_hits=cache_hits,
        source_version=source_version,
        cache_source=cache_source,
        job_id=job_id,
        metadata_lookups=metadata_lookups,
    )
