"""Pinned STRING release download and source-file parsing primitives."""

from __future__ import annotations

import gzip
import hashlib
import time
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

STRING_RELEASE = "12.5"
STRING_TAXON_ID = 9606
STRING_BASE_URL = "https://stringdb-static.org/download"
EVIDENCE_COLUMNS = (
    "neighborhood",
    "fusion",
    "cooccurrence",
    "coexpression",
    "experimental",
    "database",
    "textmining",
)


class StringSourceError(RuntimeError):
    """Raised when a pinned STRING source cannot be retrieved or parsed."""


@dataclass(frozen=True, slots=True)
class DownloadResult:
    path: Path
    url: str
    size_bytes: int
    sha256: str
    attempts: int


@dataclass(frozen=True, slots=True)
class StringInteraction:
    string_id_a: str
    string_id_b: str
    evidence_scores: Mapping[str, int]
    combined_score: int


def build_download_url(
    *, release: str = STRING_RELEASE, taxon_id: int = STRING_TAXON_ID, resource: str
) -> str:
    """Build a version-pinned, organism-filtered STRING bulk download URL."""
    if not release or any(char not in "0123456789." for char in release):
        raise ValueError("STRING release must be an explicit numeric version")
    if taxon_id < 1:
        raise ValueError("taxon_id must be positive")
    allowed = {"protein.aliases", "protein.links.detailed"}
    if resource not in allowed:
        raise ValueError(f"Unsupported STRING resource: {resource}")
    filename = f"{taxon_id}.{resource}.v{release}.txt.gz"
    return f"{STRING_BASE_URL}/{resource}.v{release}/{filename}"


def download_file(
    url: str,
    destination: Path,
    *,
    timeout_seconds: float = 60.0,
    max_retries: int = 3,
    max_bytes: int = 5_000_000_000,
    user_agent: str = "Protein3D-PPI/0.1 (+https://github.com/kakashianh/labs)",
    backoff_seconds: float = 1.0,
) -> DownloadResult:
    """Stream a source file with bounded retries and HTTP Range resume support."""
    if timeout_seconds <= 0 or max_retries < 0 or max_bytes < 1:
        raise ValueError("Invalid STRING download limits")
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        cached_hash = hashlib.sha256()
        cached_size = 0
        with destination.open("rb") as cached:
            while chunk := cached.read(1024 * 1024):
                cached_hash.update(chunk)
                cached_size += len(chunk)
        if cached_size:
            return DownloadResult(destination, url, cached_size, cached_hash.hexdigest(), 0)
    temporary = destination.with_suffix(destination.suffix + ".part")
    last_error: Exception | None = None
    for attempt in range(max_retries + 1):
        offset = temporary.stat().st_size if temporary.exists() else 0
        digest = hashlib.sha256()
        if offset:
            with temporary.open("rb") as partial:
                while chunk := partial.read(1024 * 1024):
                    digest.update(chunk)
        size = offset
        try:
            headers = {"User-Agent": user_agent, "Accept-Encoding": "identity"}
            if offset:
                headers["Range"] = f"bytes={offset}-"
            request = Request(url, headers=headers)
            with urlopen(request, timeout=timeout_seconds) as response:
                status = getattr(response, "status", 200)
                if status not in {200, 206}:
                    raise StringSourceError(f"STRING download returned HTTP {status}")
                if offset and status != 206:
                    offset = 0
                    size = 0
                    digest = hashlib.sha256()
                elif offset and status == 206:
                    content_range = response.headers.get("Content-Range", "")
                    if not content_range.startswith(f"bytes {offset}-"):
                        raise StringSourceError(
                            "STRING returned an invalid Content-Range for resume"
                        )
                mode = "ab" if offset else "wb"
                with temporary.open(mode) as output:
                    while chunk := response.read(1024 * 1024):
                        size += len(chunk)
                        if size > max_bytes:
                            raise StringSourceError(f"STRING source exceeds max_bytes={max_bytes}")
                        digest.update(chunk)
                        output.write(chunk)
                    output.flush()
            if size == 0:
                raise StringSourceError("STRING returned an empty source file")
            temporary.replace(destination)
            return DownloadResult(destination, url, size, digest.hexdigest(), attempt + 1)
        except (HTTPError, URLError, TimeoutError, OSError, StringSourceError) as exc:
            last_error = exc
            retryable = not isinstance(exc, HTTPError) or exc.code in {
                408,
                425,
                429,
                500,
                502,
                503,
                504,
            }
            if not retryable or isinstance(exc, StringSourceError):
                temporary.unlink(missing_ok=True)
                break
            if attempt < max_retries:
                retry_after = 0.0
                if isinstance(exc, HTTPError) and exc.headers is not None:
                    value = exc.headers.get("Retry-After", "0")
                    try:
                        retry_after = float(value)
                    except ValueError:
                        try:
                            retry_date = parsedate_to_datetime(value)
                            retry_after = max(0.0, (retry_date - datetime.now(UTC)).total_seconds())
                        except (TypeError, ValueError, OverflowError):
                            retry_after = 0.0
                time.sleep(max(retry_after, backoff_seconds * (2**attempt)))
    raise StringSourceError(
        f"Could not download STRING source after {max_retries + 1} attempt(s); "
        f"partial file retained at {temporary}: {last_error}"
    )


def _iter_tsv(path: Path) -> Iterator[list[str]]:
    with gzip.open(path, "rt", encoding="utf-8", newline="") as source:
        for line_number, line in enumerate(source, start=1):
            line = line.rstrip("\r\n")
            if not line:
                continue
            fields = line.split("\t")
            if line_number == 1 and fields[0].startswith("#"):
                fields[0] = fields[0].lstrip("#")
                if fields[0] in {"string_protein_id", "protein1", "protein_a"}:
                    continue
            yield fields


def iter_uniprot_aliases(
    path: Path, taxon_id: int = STRING_TAXON_ID
) -> Iterator[tuple[str, str, str]]:
    """Yield (STRING ID, UniProt accession, alias source) from STRING aliases."""
    for fields in _iter_tsv(path):
        if len(fields) == 4:
            row_taxon, protein_id, alias, source = fields
            if row_taxon != str(taxon_id):
                continue
            string_id = f"{row_taxon}.{protein_id}"
        elif len(fields) == 3:
            string_id, alias, source = fields
            if not string_id.startswith(f"{taxon_id}."):
                continue
        else:
            raise StringSourceError(f"Unexpected STRING aliases column count: {len(fields)}")
        source_token = source.casefold()
        if not alias or not ("uniprot_ac" in source_token or "uniprot_id" in source_token):
            continue
        yield string_id, alias.strip(), source.strip()


def iter_ensembl_uniprot_aliases(
    path: Path, taxon_id: int = STRING_TAXON_ID
) -> Iterator[tuple[str, str, str]]:
    """Yield only exact Ensembl_UniProt alias rows for independent live verification."""
    for fields in _iter_tsv(path):
        if len(fields) == 4:
            row_taxon, protein_id, alias, source = fields
            if row_taxon != str(taxon_id):
                continue
            string_id = f"{row_taxon}.{protein_id}"
        elif len(fields) == 3:
            string_id, alias, source = fields
            if not string_id.startswith(f"{taxon_id}."):
                continue
        else:
            raise StringSourceError(f"Unexpected STRING aliases column count: {len(fields)}")
        if alias and source.strip().casefold() == "ensembl_uniprot":
            yield string_id, alias.strip(), source.strip()


def build_crosswalk(
    cohort: Mapping[str, str],
    aliases: Iterator[tuple[str, str, str]],
) -> tuple[list[dict[str, object]], dict[str, str], dict[str, int]]:
    """Resolve exact UniProt aliases; ambiguous mappings never enter the graph."""
    candidates: dict[str, set[str]] = {accession: set() for accession in cohort}
    alias_sources: dict[tuple[str, str], set[str]] = {}
    for string_id, accession, source in aliases:
        if accession in candidates:
            candidates[accession].add(string_id)
            alias_sources.setdefault((accession, string_id), set()).add(source)

    inverse: dict[str, set[str]] = {}
    for accession, candidate_ids in candidates.items():
        for string_id in candidate_ids:
            inverse.setdefault(string_id, set()).add(accession)

    crosswalk: list[dict[str, object]] = []
    resolved: dict[str, str] = {}
    counts = {"mapped": 0, "unresolved": 0, "ambiguous": 0}
    for accession, protein_id in sorted(cohort.items()):
        string_ids = sorted(candidates[accession])
        unique_ids = [item for item in string_ids if len(inverse[item]) == 1]
        ambiguous = len(string_ids) > 1 or any(len(inverse[item]) > 1 for item in string_ids)
        status = (
            "mapped"
            if len(unique_ids) == 1 and not ambiguous
            else ("ambiguous" if string_ids else "unresolved")
        )
        if status == "mapped":
            resolved[unique_ids[0]] = protein_id
        counts[status] += 1
        crosswalk.append(
            {
                "taxon_id": STRING_TAXON_ID,
                "uniprot_accession": accession,
                "protein_id": protein_id,
                "string_ids": string_ids,
                "alias_sources": {
                    item: sorted(alias_sources.get((accession, item), set())) for item in string_ids
                },
                "mapping_status": status,
                "reason_code": None
                if status == "mapped"
                else ("NO_STRING_ALIAS" if not string_ids else "AMBIGUOUS_STRING_ALIAS"),
            }
        )
    return crosswalk, resolved, counts


def iter_detailed_interactions(path: Path) -> Iterator[StringInteraction]:
    """Parse whitespace-delimited STRING detailed links and preserve native scores."""
    with gzip.open(path, "rt", encoding="utf-8", newline="") as source:
        for line_number, line in enumerate(source, start=1):
            if not line.strip():
                continue
            fields = line.split()
            if (
                len(fields) == 10
                and fields[0].lstrip("#").casefold() == "protein1"
                and fields[1].casefold() == "protein2"
            ):
                continue
            if len(fields) != 10:
                raise StringSourceError(
                    "Expected 10 detailed-link columns at "
                    f"line {line_number}, received {len(fields)}"
                )
            string_a, string_b, *raw_scores = fields
            try:
                scores = [int(value) for value in raw_scores]
            except ValueError as exc:
                raise StringSourceError(
                    f"STRING detailed-link scores must be integers at line {line_number}"
                ) from exc
            if any(value < 0 or value > 1000 for value in scores):
                raise StringSourceError(
                    f"STRING score outside native 0..1000 range at line {line_number}"
                )
            evidence = dict(zip(EVIDENCE_COLUMNS, scores[:7], strict=True))
            yield StringInteraction(string_a, string_b, evidence, scores[7])


def canonical_edge_key(release: str, taxon_id: int, string_a: str, string_b: str) -> str:
    """Stable undirected source key independent of endpoint order."""
    left, right = sorted((string_a, string_b))
    return f"string:{release}:{taxon_id}:{left}:{right}"
