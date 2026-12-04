"""Live, fail-closed UniProtKB evidence revalidation for approved STRING aliases."""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from protein3d.ingestion.string_identity import (
    EnsemblAliasCandidate,
    UniProtEnsemblEvidence,
    normalize_ensembl_protein_id,
    verify_ensembl_alias_candidate,
)

APPROVED_ENSEMBL_BY_ACCESSION: dict[str, str] = {
    "A0A024R161": "ENSP00000363412",
    "A0A024R1R8": "ENSP00000491117",
    "A0A024R0Y4": "ENSP00000481091",
}
UNIPROTKB_RECORD_URL = "https://rest.uniprot.org/uniprotkb/{accession}.json"


@dataclass(frozen=True, slots=True)
class LiveEvidenceResult:
    accession: str
    outcome: str
    source_url: str
    retrieved_at: str
    http_status: int | None
    response_sha256: str | None
    primary_accession: str | None
    taxon_id: int | None
    observed_ensembl_ids: tuple[str, ...]
    error: str | None

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


Transport = Callable[[str, float], tuple[int, bytes]]


def _http_transport(url: str, timeout_seconds: float) -> tuple[int, bytes]:
    request = Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": "Protein3D-PPI/0.1 (+https://github.com/kakashianh/labs)",
        },
    )
    with urlopen(request, timeout=timeout_seconds) as response:
        return int(response.status), response.read()


def _observed_ensembl_ids(payload: object) -> tuple[str, ...]:
    if not isinstance(payload, dict):
        raise ValueError("UniProtKB response must be a JSON object")
    cross_references = payload.get("uniProtKBCrossReferences")
    if not isinstance(cross_references, list):
        raise ValueError("UniProtKB response is missing uniProtKBCrossReferences array")
    observed: set[str] = set()
    for item in cross_references:
        if not isinstance(item, dict) or item.get("database") != "Ensembl":
            continue
        properties = item.get("properties")
        if not isinstance(properties, list):
            continue
        for prop in properties:
            if (
                isinstance(prop, dict)
                and prop.get("key") == "ProteinId"
                and isinstance(prop.get("value"), str)
            ):
                observed.add(prop["value"])
    return tuple(sorted(observed))


def revalidate_accession(
    accession: str,
    *,
    timeout_seconds: float = 15.0,
    max_attempts: int = 3,
    transport: Transport = _http_transport,
    sleep: Callable[[float], None] = time.sleep,
) -> tuple[LiveEvidenceResult, tuple[UniProtEnsemblEvidence, ...]]:
    """Fetch and validate one approved record; errors never yield usable evidence."""
    expected = APPROVED_ENSEMBL_BY_ACCESSION.get(accession)
    url = UNIPROTKB_RECORD_URL.format(accession=accession)
    if expected is None:
        retrieved_at = datetime.now(UTC).isoformat()
        return (
            LiveEvidenceResult(
                accession, "not_approved", url, retrieved_at, None, None, None, None, (), None
            ),
            (),
        )
    if timeout_seconds <= 0 or max_attempts < 1:
        raise ValueError("timeout_seconds and max_attempts must be positive")

    last_error: str | None = None
    last_http_status: int | None = None
    last_response_sha256: str | None = None
    for attempt in range(max_attempts):
        try:
            status, raw = transport(url, timeout_seconds)
            checksum = hashlib.sha256(raw).hexdigest()
            last_http_status = status
            last_response_sha256 = checksum
            if status != 200:
                raise RuntimeError(f"UniProtKB returned HTTP {status}")
            try:
                payload = json.loads(raw)
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise ValueError(f"Invalid UniProtKB JSON: {exc}") from exc
            if not isinstance(payload, dict):
                raise ValueError("UniProtKB response must be a JSON object")
            primary = payload.get("primaryAccession")
            organism = payload.get("organism")
            if not isinstance(primary, str) or not isinstance(organism, dict):
                raise ValueError("UniProtKB response is missing primaryAccession or organism")
            taxon = organism.get("taxonId")
            if not isinstance(taxon, int) or isinstance(taxon, bool):
                raise ValueError("UniProtKB response has invalid organism.taxonId")
            observed = _observed_ensembl_ids(payload)
            expected_stable_id = normalize_ensembl_protein_id(expected)
            exact_cross_reference = False
            for observed_id in observed:
                try:
                    observed_stable_id = normalize_ensembl_protein_id(observed_id)
                except ValueError:
                    continue
                if observed_stable_id == expected_stable_id:
                    exact_cross_reference = True
                    break
            outcome = (
                "verified"
                if primary == accession and taxon == 9606 and exact_cross_reference
                else "identity_mismatch"
            )
            result = LiveEvidenceResult(
                accession,
                outcome,
                url,
                datetime.now(UTC).isoformat(),
                status,
                checksum,
                primary,
                taxon,
                observed,
                None,
            )
            if outcome != "verified":
                return result, ()
            evidence = tuple(
                UniProtEnsemblEvidence(accession, item, taxon, "UniProtKB")
                for item in observed
            )
            return result, evidence
        except (HTTPError, URLError, TimeoutError, OSError, RuntimeError, ValueError) as exc:
            last_error = f"{type(exc).__name__}: {exc}"
            if isinstance(exc, HTTPError):
                last_http_status = exc.code
                try:
                    error_body = exc.read()
                    if error_body:
                        last_response_sha256 = hashlib.sha256(error_body).hexdigest()
                except OSError:
                    pass
            if attempt + 1 < max_attempts:
                retry_after = 0.0
                if isinstance(exc, HTTPError) and exc.headers is not None:
                    raw_retry_after = exc.headers.get("Retry-After", "")
                    try:
                        retry_after = float(raw_retry_after)
                    except ValueError:
                        try:
                            retry_date = parsedate_to_datetime(raw_retry_after)
                            retry_after = max(
                                0.0, (retry_date - datetime.now(UTC)).total_seconds()
                            )
                        except (TypeError, ValueError, OverflowError):
                            retry_after = 0.0
                sleep(min(max(retry_after, 2**attempt), 30))
    return (
        LiveEvidenceResult(
            accession,
            "request_failed",
            url,
            datetime.now(UTC).isoformat(),
            last_http_status,
            last_response_sha256,
            None,
            None,
            (),
            last_error or "UniProtKB request failed",
        ),
        (),
    )


def revalidate_approved_accessions(
    accessions: list[str] | tuple[str, ...],
    *,
    timeout_seconds: float = 15.0,
    max_attempts: int = 3,
    transport: Transport = _http_transport,
    sleep: Callable[[float], None] = time.sleep,
) -> tuple[dict[str, LiveEvidenceResult], dict[str, tuple[UniProtEnsemblEvidence, ...]]]:
    """Re-fetch every approved accession in the cohort; never read a stale cache."""
    results: dict[str, LiveEvidenceResult] = {}
    evidence: dict[str, tuple[UniProtEnsemblEvidence, ...]] = {}
    for accession in sorted(set(accessions)):
        if accession not in APPROVED_ENSEMBL_BY_ACCESSION:
            continue
        result, records = revalidate_accession(
            accession,
            timeout_seconds=timeout_seconds,
            max_attempts=max_attempts,
            transport=transport,
            sleep=sleep,
        )
        results[accession] = result
        if records:
            evidence[accession] = records
    return results, evidence


def verified_string_alias(
    *,
    string_id: str,
    alias: str,
    source: str,
    taxon_id: int,
    accession: str,
    evidence: tuple[UniProtEnsemblEvidence, ...],
) -> bool:
    """Apply PP-14B.1 exact verifier to one live-backed STRING alias row."""
    return verify_ensembl_alias_candidate(
        EnsemblAliasCandidate(string_id, alias, source, taxon_id),
        evidence,
        expected_accession=accession,
        expected_taxon_id=9606,
    )
