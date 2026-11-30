"""Command-line entry points for the Protein3D-PPI workspace."""

from __future__ import annotations

import argparse
from datetime import UTC, datetime
from pathlib import Path

from protein3d.config import get_settings


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line argument parser."""
    parser = argparse.ArgumentParser(
        prog="protein3d",
        description="Protein 3D structure and protein-protein interaction workspace",
    )
    parser.add_argument("--version", action="version", version="%(prog)s 0.1.0")
    commands = parser.add_subparsers(dest="command")

    crawl = commands.add_parser(
        "alphafold-crawl",
        help="crawl a bounded cohort of AlphaFold DB structure predictions",
    )
    crawl.add_argument(
        "--sample-limit",
        type=int,
        default=None,
        help="maximum resolved UniProt mappings to process (default: configured safe limit)",
    )
    parse_structures = commands.add_parser(
        "structure-parse",
        help="parse AlphaFold mmCIF artifacts and validate chain-to-protein mappings",
    )
    parse_structures.add_argument("--limit", type=int, default=10)
    parse_structures.add_argument(
        "--manifest",
        type=Path,
        required=True,
        help="PP-13 JSONL manifest containing downloaded and verified structures",
    )
    parse_structures.add_argument(
        "--output-dir", type=Path, default=Path("data/processed/structures")
    )

    bootstrap = commands.add_parser(
        "uniprot-bootstrap",
        help="bootstrap the UniProt human reference-proteome cohort into PostgreSQL",
    )
    bootstrap_group = bootstrap.add_mutually_exclusive_group()
    bootstrap_group.add_argument(
        "--sample-limit",
        type=int,
        default=None,
        help="maximum number of entries to import (default: configured safe limit)",
    )
    bootstrap_group.add_argument(
        "--all",
        action="store_true",
        help="explicitly import the complete configured proteome",
    )
    bootstrap.add_argument("--proteome", default=None, help="UniProt proteome accession")
    bootstrap.add_argument(
        "--taxonomy-id", type=int, default=None, help="expected NCBI taxonomy ID"
    )
    bootstrap.add_argument(
        "--manifest",
        type=Path,
        default=None,
        help="JSONL cohort manifest output path (default: data/manifests with UTC timestamp)",
    )

    crawl.add_argument(
        "--manifest",
        type=Path,
        default=None,
        help="JSONL manifest output path (default: data/manifests with UTC timestamp)",
    )
    return parser


def main() -> int:
    """Run the selected domain command."""
    parser = build_parser()
    args = parser.parse_args()
    if args.command == "alphafold-crawl":
        return _run_alphafold_crawl(args.sample_limit, args.manifest)
    if args.command == "structure-parse":
        return _run_structure_parse(args.limit, args.output_dir, args.manifest)
    if args.command == "uniprot-bootstrap":
        return _run_uniprot_bootstrap(
            args.sample_limit, args.all, args.proteome, args.taxonomy_id, args.manifest
        )
    return 0


def _run_alphafold_crawl(sample_limit: int | None, manifest: Path | None) -> int:
    from protein3d.ingestion.alphafold_crawler import run_configured_crawl
    from protein3d.metadata.database import build_engine, build_session_factory, session_scope

    settings = get_settings()
    manifest_path = manifest or Path("data/manifests") / (
        f"alphafold-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}.jsonl"
    )
    engine = build_engine(settings)
    factory = build_session_factory(engine)
    try:
        with session_scope(factory) as session:
            summary = run_configured_crawl(
                session,
                settings,
                manifest_path,
                sample_limit=sample_limit,
            )
        print(
            "AlphaFold crawl finished: "
            f"discovered={summary.discovered}, downloaded={summary.downloaded}, "
            f"no_model={summary.no_model}, unsupported={summary.unsupported}, "
            f"failed={summary.failed} "
            f"(retryable={summary.retryable_failed}, permanent={summary.permanent_failed}), "
            f"dataset_run_id={summary.dataset_run_id}, job_id={summary.job_id}, "
            f"manifest={summary.manifest_path}"
        )
        return 1 if summary.failed else 0
    finally:
        engine.dispose()


def _run_uniprot_bootstrap(
    sample_limit: int | None,
    all_records: bool,
    proteome_accession: str | None,
    taxonomy_id: int | None,
    manifest: Path | None,
) -> int:
    from protein3d.ingestion.uniprot_bootstrap import run_configured_bootstrap
    from protein3d.metadata.database import build_engine, build_session_factory, session_scope

    settings = get_settings()
    manifest_path = manifest or Path("data/manifests") / (
        f"uniprot-reference-proteome-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}.jsonl"
    )
    engine = build_engine(settings)
    factory = build_session_factory(engine)
    try:
        with session_scope(factory) as session:
            summary = run_configured_bootstrap(
                session,
                settings,
                manifest_path,
                sample_limit=sample_limit,
                all_records=all_records,
                proteome_accession=proteome_accession,
                taxonomy_id=taxonomy_id,
            )
        print(
            "UniProt cohort bootstrap finished: "
            f"proteome={summary.proteome_accession}, taxonomy_id={summary.taxonomy_id}, "
            f"release={summary.source_version or 'unknown'}, "
            f"source_rows={summary.source_rows}, inserted={summary.inserted}, "
            f"updated={summary.updated}, unchanged={summary.unchanged}, "
            f"mappings_inserted={summary.mappings_inserted}, "
            f"mappings_updated={summary.mappings_updated}, "
            f"duplicates={summary.duplicates}, rejected={summary.rejected}, "
            f"isoforms_skipped={summary.isoforms_skipped}, pages={summary.pages}, "
            f"dataset_run_id={summary.dataset_run_id}, job_id={summary.job_id}, "
            f"manifest={summary.manifest_path}"
        )
        return 0
    finally:
        engine.dispose()


def _run_structure_parse(limit: int, output_dir: Path, manifest: Path) -> int:
    from protein3d.ingestion.minio_storage import MinioObjectStore
    from protein3d.metadata.database import build_engine, build_session_factory
    from protein3d.structures.repository import process_structures

    settings = get_settings()
    engine = build_engine(settings)
    factory = build_session_factory(engine)
    object_store = MinioObjectStore(
        endpoint=settings.object_storage_endpoint,
        bucket=settings.object_storage_bucket,
        access_key=settings.object_storage_access_key,
        secret_key=settings.object_storage_secret_key.get_secret_value(),
        secure=settings.object_storage_secure,
        timeout_seconds=settings.external_request_timeout_seconds,
    )
    try:
        with factory() as session:
            results = process_structures(
                session,
                object_store=object_store,
                bucket=settings.object_storage_bucket,
                output_dir=output_dir,
                manifest_path=manifest,
                limit=limit,
            )
        verified = sum(item.verified_associations for item in results)
        ambiguous = sum(item.ambiguous_chains for item in results)
        mismatches = sum(item.mismatching_chains for item in results)
        failed = sum(item.status == "failed" for item in results)
        print(
            "Structure parsing finished: "
            f"structures={len(results)}, verified_associations={verified}, "
            f"ambiguous_chains={ambiguous}, mismatching_chains={mismatches}, "
            f"failed_structures={failed}, manifest={manifest}, output_dir={output_dir}"
        )
        for item in results:
            print(
                f"{item.source_structure_id}: status={item.status}, "
                f"chains={item.parsed_chains}, verified={item.verified_associations}, "
                f"ambiguous={item.ambiguous_chains}, mismatch={item.mismatching_chains}, "
                f"output={item.output_path}, reason={item.reason}"
            )
        return 1 if failed else 0
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
