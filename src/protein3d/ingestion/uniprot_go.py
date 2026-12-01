"""Retrieve and persist evidence-bearing UniProt GO cross-references (PP-15)."""

# ruff: noqa: I001
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from sqlalchemy import and_, case, select
from sqlalchemy.orm import Session

from protein3d.config import Settings
from protein3d.metadata.models import GOAnnotation, Protein, ProteinIdMapping


GO_ASPECTS = {"F", "P", "C"}


class UniProtGOError(RuntimeError):
    """UniProt GO retrieval or response-contract error."""


@dataclass(frozen=True, slots=True)
class GOAnnotationSummary:
    proteins_requested: int
    proteins_retrieved: int
    annotations_seen: int
    annotations_inserted: int
    annotations_unchanged: int
    proteins_failed: int
    source_version: str


def parse_go_annotations(entry: Any) -> list[dict[str, Any]]:
    """Extract GO term, aspect, evidence, qualifier and reference from UniProt JSON."""
    if not isinstance(entry, dict):
        raise UniProtGOError("UniProt entry must be a JSON object")
    annotations: dict[tuple[str, str, str, str | None, str | None], dict[str, Any]] = {}
    xrefs = entry.get("uniProtKBCrossReferences", [])
    if not isinstance(xrefs, list):
        raise UniProtGOError("UniProt cross-reference collection is invalid")
    for xref in xrefs:
        if not isinstance(xref, dict) or xref.get("database") != "GO":
            continue
        term_id = xref.get("id")
        if not isinstance(term_id, str) or not re.fullmatch(r"GO:\d{7}", term_id):
            continue
        props = xref.get("properties", [])
        values = (
            {
                item.get("key"): item.get("value")
                for item in props
                if isinstance(item, dict) and isinstance(item.get("key"), str)
            }
            if isinstance(props, list)
            else {}
        )
        term = values.get("GoTerm", "")
        aspect = term.split(":", 1)[0] if isinstance(term, str) else ""
        if aspect not in GO_ASPECTS:
            continue
        evidence_raw = values.get("GoEvidenceType", "")
        if not isinstance(evidence_raw, str) or not evidence_raw:
            continue
        evidence_code, separator, evidence_source = evidence_raw.partition(":")
        if not re.fullmatch(r"[A-Z]{2,4}", evidence_code):
            continue
        qualifier_raw = values.get("GoQualifier")
        qualifier = (
            qualifier_raw.strip()
            if isinstance(qualifier_raw, str) and qualifier_raw.strip()
            else None
        )
        reference_raw = values.get("GoReference")
        reference = (
            reference_raw.strip()
            if isinstance(reference_raw, str) and reference_raw.strip()
            else None
        )
        key = (term_id, evidence_code, aspect, qualifier, reference)
        annotations[key] = {
            "term_id": term_id,
            "aspect": aspect,
            "evidence_code": evidence_code,
            "qualifier": qualifier,
            "reference": reference,
            "annotation_metadata": {
                "go_term_label": (
                    term.split(":", 1)[1] if isinstance(term, str) and ":" in term else None
                ),
                "evidence_source": evidence_source if separator else None,
                "raw_properties": values,
                "retrieved_at": datetime.now(UTC).isoformat(),
            },
        }
    return [annotations[key] for key in sorted(annotations)]


def _fetch_entry(
    base_url: str, accession: str, timeout: float, retries: int
) -> tuple[dict[str, Any], str]:
    url = f"{base_url.rstrip('/')}/uniprotkb/{accession}.json"
    for attempt in range(retries + 1):
        request = Request(
            url,
            headers={
                "Accept": "application/json",
                "User-Agent": "protein3d-ppi/0.1 (+https://github.com/kakashianh/labs)",
            },
        )
        try:
            with urlopen(request, timeout=timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
                if not isinstance(payload, dict):
                    raise UniProtGOError(f"Invalid UniProt entry response for {accession}")
                release = response.headers.get("X-UniProt-Release") or (
                    f"api-snapshot:{datetime.now(UTC).date().isoformat()}"
                )
                return payload, release
        except HTTPError as exc:
            if exc.code not in (429, 500, 502, 503, 504) or attempt >= retries:
                raise UniProtGOError(
                    f"UniProt GO retrieval HTTP {exc.code} for {accession}"
                ) from exc
            retry_after = exc.headers.get("Retry-After")
            delay = (
                min(float(retry_after), 60.0)
                if retry_after and retry_after.isdigit()
                else min(2**attempt, 30)
            )
            time.sleep(delay)
        except (URLError, TimeoutError, json.JSONDecodeError) as exc:
            if attempt >= retries:
                raise UniProtGOError(f"UniProt GO retrieval failed for {accession}") from exc
            time.sleep(min(2**attempt, 30))
    raise UniProtGOError(f"UniProt GO retrieval exhausted retries for {accession}")


def _canonical_cohort(
    session: Session, taxonomy_id: int, sample_limit: int | None
) -> list[tuple[str, Protein]]:
    """Return one verified canonical accession per original cohort UUID."""
    resolved = (
        select(ProteinIdMapping.canonical_accession)
        .where(
            ProteinIdMapping.protein_id == Protein.protein_id,
            ProteinIdMapping.source == "uniprot_secondary",
            ProteinIdMapping.mapping_status.in_(("resolved", "merged")),
            ProteinIdMapping.canonical_accession.is_not(None),
        )
        .order_by(ProteinIdMapping.created_at.desc())
        .limit(1)
        .correlate(Protein)
        .scalar_subquery()
    )
    resolution_status = (
        select(ProteinIdMapping.mapping_status)
        .where(
            ProteinIdMapping.protein_id == Protein.protein_id,
            ProteinIdMapping.source == "uniprot_secondary",
        )
        .order_by(ProteinIdMapping.created_at.desc())
        .limit(1)
        .correlate(Protein)
        .scalar_subquery()
    )
    canonical = case(
        (
            resolution_status.in_(("resolved", "merged")),
            resolved,
        ),
        (resolution_status.is_not(None), None),
        else_=Protein.canonical_accession,
    )
    rows = session.execute(
        select(canonical, Protein)
        .join(
            ProteinIdMapping,
            and_(
                ProteinIdMapping.protein_id == Protein.protein_id,
                ProteinIdMapping.source == "uniprot",
                ProteinIdMapping.mapping_status == "resolved",
                ProteinIdMapping.source_id == Protein.canonical_accession,
            ),
        )
        .where(Protein.organism_id == str(taxonomy_id), canonical.is_not(None))
        .distinct()
        .order_by(canonical)
    ).all()
    unique: dict[str, Protein] = {}
    for accession, protein in rows:
        if accession in unique and unique[accession].protein_id != protein.protein_id:
            raise UniProtGOError(f"Canonical accession {accession} maps to multiple cohort UUIDs")
        unique[accession] = protein
    items = sorted(unique.items())
    return items[:sample_limit] if sample_limit is not None else items


def run_go_annotation_ingestion(
    session: Session,
    settings: Settings,
    *,
    sample_limit: int | None = None,
) -> GOAnnotationSummary:
    """Fetch GO cross-references for the resolved cohort and persist idempotently."""
    if sample_limit is not None and sample_limit < 1:
        raise ValueError("sample_limit must be positive")
    cohort = _canonical_cohort(session, settings.uniprot_taxonomy_id, sample_limit)
    if not cohort:
        raise RuntimeError("No canonical UniProt cohort found; run uniprot-resolve first")
    retrieved = inserted = unchanged = failed = seen = 0
    releases: set[str] = set()
    for accession, protein in cohort:
        try:
            entry, release = _fetch_entry(
                settings.uniprot_api_base_url,
                accession,
                settings.external_request_timeout_seconds,
                settings.external_max_retries,
            )
        except UniProtGOError:
            failed += 1
            continue
        organism = entry.get("organism")
        taxon = organism.get("taxonId") if isinstance(organism, dict) else None
        if taxon != settings.uniprot_taxonomy_id:
            failed += 1
            continue
        retrieved += 1
        releases.add(release)
        for annotation in parse_go_annotations(entry):
            seen += 1
            query = select(GOAnnotation).where(
                GOAnnotation.protein_id == protein.protein_id,
                GOAnnotation.term_id == annotation["term_id"],
                GOAnnotation.aspect == annotation["aspect"],
                GOAnnotation.evidence_code == annotation["evidence_code"],
                (
                    GOAnnotation.qualifier.is_(None)
                    if annotation["qualifier"] is None
                    else GOAnnotation.qualifier == annotation["qualifier"]
                ),
                (
                    GOAnnotation.reference.is_(None)
                    if annotation["reference"] is None
                    else GOAnnotation.reference == annotation["reference"]
                ),
                GOAnnotation.source_version == release,
            )
            existing = session.scalar(query)
            if existing is not None:
                unchanged += 1
                continue
            session.add(
                GOAnnotation(
                    protein_id=protein.protein_id,
                    annotation_source="uniprot",
                    source_version=release,
                    **annotation,
                )
            )
            inserted += 1
    session.flush()
    source_version = ",".join(sorted(releases)) if releases else "unavailable"
    return GOAnnotationSummary(
        proteins_requested=len(cohort),
        proteins_retrieved=retrieved,
        annotations_seen=seen,
        annotations_inserted=inserted,
        annotations_unchanged=unchanged,
        proteins_failed=failed,
        source_version=source_version,
    )
