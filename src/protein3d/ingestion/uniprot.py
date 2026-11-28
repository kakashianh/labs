"""UniProt REST API adapter for reproducible reference-proteome retrieval."""

from __future__ import annotations

import json
import re
import time
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urljoin, urlsplit
from urllib.request import Request, urlopen

UNIPROT_API_BASE = "https://rest.uniprot.org"
UNIPROT_SOURCE = "uniprot"
UNIPROT_USER_AGENT = "protein3d-ppi/0.1 (+https://github.com/kakashianh/labs)"
UNIPROT_FIELDS = (
    "accession,protein_name,gene_names,organism_id,length,sequence"
)


class UniProtError(Exception):
    """Base exception for UniProt retrieval and contract failures."""


class UniProtRetryableError(UniProtError):
    """A transient network or rate-limit error that can be retried later."""


class UniProtPermanentError(UniProtError):
    """A permanent request or response-contract error."""


class UniProtContractError(UniProtPermanentError):
    """The UniProt response does not match the supported API contract."""


class UniProtRejectedRecord(ValueError):
    """A single source record is invalid for the requested cohort."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True, slots=True)
class UniProtProtein:
    """Validated canonical UniProtKB protein entry."""

    accession: str
    taxonomy_id: int
    protein_name: str | None
    gene_names: tuple[str, ...]
    sequence_length: int | None
    sequence: str | None


@dataclass(frozen=True, slots=True)
class UniProtPage:
    """One API page and the source metadata needed for provenance."""

    records: tuple[dict[str, Any], ...]
    raw_content: bytes
    release: str | None
    release_date: str | None
    total_results: int | None
    next_url: str | None


def parse_uniprot_entry(payload: Any, expected_taxonomy_id: int) -> UniProtProtein:
    """Parse one UniProtKB JSON result; import canonical accessions only."""
    if not isinstance(payload, dict):
        raise UniProtRejectedRecord("invalid_record_shape")

    accession = payload.get("primaryAccession")
    if not isinstance(accession, str):
        raise UniProtRejectedRecord("missing_primary_accession")
    if "-" in accession:
        raise UniProtRejectedRecord("isoform_accession_not_imported")
    if not re.fullmatch(r"[A-Z0-9]{6,10}", accession):
        raise UniProtRejectedRecord("invalid_primary_accession")

    organism = payload.get("organism")
    taxonomy_id = organism.get("taxonId") if isinstance(organism, dict) else None
    if not isinstance(taxonomy_id, int):
        raise UniProtRejectedRecord("missing_taxonomy_id")
    if taxonomy_id != expected_taxonomy_id:
        raise UniProtRejectedRecord("out_of_taxonomy")

    sequence_data = payload.get("sequence")
    sequence: str | None = None
    sequence_length: int | None = None
    if isinstance(sequence_data, dict):
        raw_sequence = sequence_data.get("value")
        raw_length = sequence_data.get("length")
        if isinstance(raw_sequence, str):
            sequence = raw_sequence.strip().upper()
        if isinstance(raw_length, int) and not isinstance(raw_length, bool):
            sequence_length = raw_length
    if sequence is not None:
        if not sequence or not re.fullmatch(r"[ACDEFGHIKLMNPQRSTVWYBXZJUO]+", sequence):
            raise UniProtRejectedRecord("invalid_sequence")
        if sequence_length is not None and len(sequence) != sequence_length:
            raise UniProtRejectedRecord("sequence_length_mismatch")
        sequence_length = len(sequence)

    description = payload.get("proteinDescription")
    protein_name: str | None = None
    if isinstance(description, dict):
        recommended = description.get("recommendedName")
        if isinstance(recommended, dict):
            full_name = recommended.get("fullName")
            if isinstance(full_name, dict) and isinstance(full_name.get("value"), str):
                protein_name = full_name["value"].strip() or None
        if protein_name is None:
            submission_names = description.get("submissionNames")
            if isinstance(submission_names, list) and submission_names:
                first = submission_names[0]
                full_name = first.get("fullName") if isinstance(first, dict) else None
                if isinstance(full_name, dict) and isinstance(full_name.get("value"), str):
                    protein_name = full_name["value"].strip() or None

    genes: list[str] = []
    raw_genes = payload.get("genes")
    if isinstance(raw_genes, list):
        for gene in raw_genes:
            if not isinstance(gene, dict):
                continue
            gene_name = gene.get("geneName")
            value = gene_name.get("value") if isinstance(gene_name, dict) else None
            if isinstance(value, str) and value.strip() and value.strip() not in genes:
                genes.append(value.strip())

    return UniProtProtein(
        accession=accession,
        taxonomy_id=taxonomy_id,
        protein_name=protein_name,
        gene_names=tuple(genes),
        sequence_length=sequence_length,
        sequence=sequence,
    )


def _next_link(link_header: str | None) -> str | None:
    if not link_header:
        return None
    for part in link_header.split(","):
        match = re.search(r"<([^>]+)>;\s*rel=\"?next\"?", part.strip())
        if match:
            return match.group(1)
    return None


def _retry_delay(retry_after: str | None, attempt: int) -> float:
    if retry_after:
        try:
            return min(max(float(retry_after), 0.0), 60.0)
        except ValueError:
            try:
                retry_at = parsedate_to_datetime(retry_after)
                if retry_at.tzinfo is None:
                    retry_at = retry_at.replace(tzinfo=UTC)
                return min(max((retry_at - datetime.now(UTC)).total_seconds(), 0.0), 60.0)
            except (TypeError, ValueError, OverflowError):
                pass
    return min(2.0**attempt, 30.0)


class UniProtClient:
    """Small stdlib client for paginated UniProtKB search responses."""

    def __init__(
        self,
        base_url: str = UNIPROT_API_BASE,
        timeout_seconds: float = 30.0,
        max_retries: int = 3,
        page_size: int = 500,
        user_agent: str = UNIPROT_USER_AGENT,
    ) -> None:
        if timeout_seconds <= 0 or max_retries < 0:
            raise ValueError("timeout must be positive and max_retries non-negative")
        if page_size < 1 or page_size > 500:
            raise ValueError("UniProt page_size must be between 1 and 500")
        self.base_url = base_url.rstrip("/")
        parsed_base = urlsplit(self.base_url)
        if (
            parsed_base.scheme != "https"
            or not parsed_base.hostname
            or parsed_base.username
            or parsed_base.password
            or parsed_base.path not in ("", "/")
        ):
            raise ValueError("UniProt API base URL must be an HTTPS origin without credentials")
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries
        self.page_size = page_size
        self.user_agent = user_agent

    def initial_url(self, proteome_accession: str, page_size: int | None = None) -> str:
        if not re.fullmatch(r"UP[0-9]{9}", proteome_accession):
            raise ValueError("Invalid UniProt proteome accession")
        requested_page_size = page_size if page_size is not None else self.page_size
        if requested_page_size < 1 or requested_page_size > self.page_size:
            raise ValueError("requested page_size must be between 1 and configured page_size")
        query = urlencode(
            {
                "query": f"proteome:{proteome_accession}",
                "format": "json",
                "fields": UNIPROT_FIELDS,
                "size": str(requested_page_size),
                "sort": "accession asc",
            }
        )
        return f"{self.base_url}/uniprotkb/search?{query}"

    def fetch_page(self, url: str) -> UniProtPage:
        """Fetch and validate one page, preserving the exact response bytes."""
        self._validate_url(url)
        for attempt in range(self.max_retries + 1):
            request = Request(
                url,
                headers={"Accept": "application/json", "User-Agent": self.user_agent},
            )
            try:
                with urlopen(request, timeout=self.timeout_seconds) as response:
                    raw_content = response.read()
                    payload = json.loads(raw_content.decode("utf-8"))
                    if not isinstance(payload, dict) or not isinstance(
                        payload.get("results"), list
                    ):
                        raise UniProtContractError(
                            "UniProt search response must contain a results list"
                        )
                    results = payload["results"]
                    if any(not isinstance(item, dict) for item in results):
                        raise UniProtContractError("UniProt results contain a non-object record")
                    total_raw = response.headers.get("X-Total-Results")
                    try:
                        total_results = int(total_raw) if total_raw is not None else None
                    except ValueError as exc:
                        raise UniProtContractError(
                            "UniProt X-Total-Results header is not an integer"
                        ) from exc
                    next_link = _next_link(response.headers.get("Link"))
                    next_url = urljoin(url, next_link) if next_link else None
                    if next_url:
                        self._validate_url(next_url)
                    return UniProtPage(
                        records=tuple(results),
                        raw_content=raw_content,
                        release=response.headers.get("X-UniProt-Release"),
                        release_date=response.headers.get("X-UniProt-Release-Date"),
                        total_results=total_results,
                        next_url=next_url,
                    )
            except HTTPError as exc:
                if exc.code == 429 or exc.code >= 500:
                    if attempt >= self.max_retries:
                        raise UniProtRetryableError(
                            f"UniProt HTTP {exc.code} after retries"
                        ) from exc
                    delay = _retry_delay(exc.headers.get("Retry-After"), attempt)
                else:
                    raise UniProtPermanentError(f"UniProt HTTP {exc.code}") from exc
            except json.JSONDecodeError as exc:
                raise UniProtContractError("UniProt returned malformed JSON") from exc
            except (URLError, TimeoutError) as exc:
                if attempt >= self.max_retries:
                    raise UniProtRetryableError(
                        "UniProt request failed after retries"
                    ) from exc
                delay = _retry_delay(None, attempt)
            time.sleep(delay)
        raise UniProtRetryableError("UniProt request exhausted retries")

    def iter_pages(
        self, proteome_accession: str, sample_limit: int | None = None
    ) -> Iterator[UniProtPage]:
        """Yield pages in API order, stopping after the requested bounded sample."""
        if sample_limit is not None and sample_limit < 1:
            raise ValueError("sample_limit must be positive or None for the full proteome")
        requested_size = min(self.page_size, sample_limit) if sample_limit is not None else None
        url: str | None = self.initial_url(proteome_accession, page_size=requested_size)
        yielded = 0
        visited: set[str] = set()
        while url is not None:
            if url in visited:
                raise UniProtContractError("UniProt pagination returned a repeated next-page URL")
            visited.add(url)
            page = self.fetch_page(url)
            if sample_limit is not None:
                remaining = sample_limit - yielded
                if remaining <= 0:
                    break
                records = page.records[:remaining]
                page = UniProtPage(
                    records=tuple(records),
                    raw_content=page.raw_content,
                    release=page.release,
                    release_date=page.release_date,
                    total_results=page.total_results,
                    next_url=page.next_url,
                )
            yielded += len(page.records)
            yield page
            if sample_limit is not None and yielded >= sample_limit:
                break
            url = page.next_url

    def _validate_url(self, url: str) -> None:
        parsed = urlsplit(url)
        base = urlsplit(self.base_url)
        if (
            parsed.scheme != "https"
            or (parsed.hostname, parsed.port) != (base.hostname, base.port)
            or parsed.username
            or parsed.password
        ):
            raise UniProtContractError(
                "UniProt pagination link escaped the configured HTTPS origin"
            )
