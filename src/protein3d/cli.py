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

    string_crawl = commands.add_parser(
        "string-crawl",
        help=("ingest a pinned STRING human PPI release and publish the PP-12A induced subgraph"),
    )
    string_crawl.add_argument(
        "--release", default="12.5", help="explicit STRING release (default: 12.5)"
    )
    string_crawl.add_argument(
        "--taxon-id", type=int, default=9606, help="NCBI taxonomy ID (PP-14: 9606)"
    )
    string_crawl.add_argument(
        "--confidence-threshold",
        type=int,
        default=700,
        help="native STRING score threshold 0..1000",
    )
    string_crawl.add_argument(
        "--sample-limit",
        type=int,
        default=None,
        help="limit the PP-12A cohort for a bounded smoke run",
    )
    string_crawl.add_argument(
        "--expected-aliases-sha256",
        required=True,
        help="required SHA-256 pin for the STRING aliases artifact before ingestion",
    )
    string_crawl.add_argument(
        "--manifest", type=Path, default=None, help="JSONL manifest output path"
    )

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

    resolve = commands.add_parser(
        "uniprot-resolve",
        help="resolve original cohort accessions through authoritative UniProt ID Mapping",
    )
    resolve.add_argument("--sample-limit", type=int, default=None)
    resolve.add_argument("--chunk-size", type=int, default=None)
    resolve.add_argument("--chunk-index", type=int, default=None)
    resolve.add_argument(
        "--refresh-cache",
        action="store_true",
        help="bypass the selected chunk cache and submit a fresh UniProt ID Mapping job",
    )
    go = commands.add_parser(
        "uniprot-go",
        help="retrieve and persist evidence-bearing UniProt GO annotations",
    )
    go.add_argument("--sample-limit", type=int, default=None)

    identity_validate = commands.add_parser(
        "string-identity-validate",
        help="validate approved STRING Ensembl aliases without running PPI ingestion",
    )
    identity_validate.add_argument("--sample-limit", type=int, default=None)
    identity_validate.add_argument(
        "--aliases-file", type=Path, required=True, help="existing STRING 12.5 human aliases gzip"
    )
    identity_validate.add_argument(
        "--expected-aliases-sha256",
        required=True,
        help="required SHA-256 pin for the supplied aliases artifact",
    )
    identity_validate.add_argument(
        "--output", type=Path, required=True, help="local JSONL evidence report path"
    )

    crawl.add_argument(
        "--manifest",
        type=Path,
        default=None,
        help="JSONL manifest output path (default: data/manifests with UTC timestamp)",
    )
    spark_ingest = commands.add_parser(
        "spark-ingest",
        help="verify a pinned source manifest and create bounded PP-17 Spark staging datasets",
    )
    spark_ingest.add_argument(
        "--manifest-uri",
        required=True,
        help="exact s3:// URI of the STRING manifest",
    )
    spark_ingest.add_argument(
        "--expected-manifest-sha256",
        required=True,
        help="required SHA-256 pin for the source manifest",
    )
    spark_ingest.add_argument("--sample-limit", type=int, default=10)
    spark_ingest.add_argument("--output-dir", type=Path, default=Path("data/processed/pp17"))

    canonical_stage = commands.add_parser(
        "canonical-association-stage",
        help="reconcile PP-17 STRING crosswalk rows to existing canonical protein UUIDs",
    )
    canonical_stage.add_argument(
        "--crosswalk-dir",
        type=Path,
        required=True,
        help="PP-17 string-crosswalk Parquet staging directory",
    )
    canonical_stage.add_argument(
        "--mapping-snapshot",
        type=Path,
        default=Path("data/cache/pp18/primary-uniprot-mappings.jsonl"),
    )
    canonical_stage.add_argument(
        "--mapping-manifest",
        type=Path,
        default=Path("data/cache/pp18/primary-uniprot-mappings.manifest.json"),
    )
    canonical_stage.add_argument("--sample-limit", type=int, default=10)
    canonical_stage.add_argument(
        "--output-dir", type=Path, default=Path("data/processed/pp18")
    )

    return parser


def main() -> int:
    """Run the selected domain command."""
    parser = build_parser()
    args = parser.parse_args()
    if args.command == "string-crawl":
        return _run_string_crawl(
            args.release,
            args.taxon_id,
            args.confidence_threshold,
            args.sample_limit,
            args.expected_aliases_sha256,
            args.manifest,
        )
    if args.command == "alphafold-crawl":
        return _run_alphafold_crawl(args.sample_limit, args.manifest)
    if args.command == "structure-parse":
        return _run_structure_parse(args.limit, args.output_dir, args.manifest)
    if args.command == "uniprot-bootstrap":
        return _run_uniprot_bootstrap(
            args.sample_limit, args.all, args.proteome, args.taxonomy_id, args.manifest
        )
    if args.command == "uniprot-resolve":
        return _run_uniprot_resolve(
            args.sample_limit, args.chunk_size, args.chunk_index, args.refresh_cache
        )
    if args.command == "uniprot-go":
        return _run_uniprot_go(args.sample_limit)
    if args.command == "spark-ingest":
        return _run_spark_ingest(
            args.manifest_uri,
            args.expected_manifest_sha256,
            args.sample_limit,
            args.output_dir,
        )
    if args.command == "canonical-association-stage":
        return _run_canonical_association_stage(
            args.crosswalk_dir,
            args.mapping_snapshot,
            args.mapping_manifest,
            args.sample_limit,
            args.output_dir,
        )
    if args.command == "string-identity-validate":
        return _run_string_identity_validate(
            args.aliases_file,
            args.expected_aliases_sha256,
            args.output,
            args.sample_limit,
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


def _run_string_crawl(
    release: str,
    taxon_id: int,
    confidence_threshold: int,
    sample_limit: int | None,
    expected_aliases_sha256: str,
    manifest: Path | None,
) -> int:
    from protein3d.ingestion.string_crawler import run_string_crawl
    from protein3d.metadata.database import build_engine, build_session_factory, session_scope

    settings = get_settings()
    manifest_path = manifest or Path("data/manifests") / (
        f"string-{release}-human-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}.jsonl"
    )
    engine = build_engine(settings)
    factory = build_session_factory(engine)
    try:
        with session_scope(factory) as session:
            summary = run_string_crawl(
                session,
                settings,
                manifest_path,
                release=release,
                taxon_id=taxon_id,
                confidence_threshold=confidence_threshold,
                sample_limit=sample_limit,
                expected_aliases_sha256=expected_aliases_sha256,
            )
        print(
            "STRING crawl finished: "
            f"release={summary.release}, taxon_id={summary.taxon_id}, "
            f"cohort={summary.cohort_size}, mapped={summary.mapped_proteins}, "
            f"unresolved={summary.unresolved_proteins}, ambiguous={summary.ambiguous_proteins}, "
            f"source_rows={summary.source_rows}, "
            f"unique_edges={summary.unique_mapped_interactions}, "
            f"accepted={summary.accepted_interactions}, below_threshold={summary.below_threshold}, "
            f"out_of_cohort={summary.out_of_cohort}, self_loops={summary.self_loops}, "
            f"duplicates={summary.duplicate_observations}, "
            f"dataset_run_id={summary.dataset_run_id}, job_id={summary.job_id}, "
            f"manifest_uri={summary.manifest_uri}, "
            f"validated_uri={summary.validated_dataset_uri}, "
            f"quality_uri={summary.quality_report_uri}"
        )
        return 0
    finally:
        engine.dispose()


def _run_uniprot_resolve(
    sample_limit: int | None,
    chunk_size: int | None = None,
    chunk_index: int | None = None,
    refresh_cache: bool = False,
) -> int:
    from protein3d.ingestion.uniprot_resolution import (
        UniProtMetadataError,
        run_accession_resolution,
    )
    from protein3d.metadata.database import build_engine, build_session_factory, session_scope

    settings = get_settings()
    engine = build_engine(settings)
    factory = build_session_factory(engine)
    try:
        with session_scope(factory) as session:
            summary = run_accession_resolution(
                session,
                settings,
                sample_limit=sample_limit,
                chunk_size=chunk_size,
                chunk_index=chunk_index,
                refresh_cache=refresh_cache,
            )
        print(
            "UniProt accession resolution finished: "
            f"input={summary.input_count}, resolved={summary.resolved}, "
            f"unchanged={summary.unchanged}, ambiguous={summary.ambiguous}, "
            f"unresolved={summary.unresolved}, inserted={summary.mapping_rows_inserted}, "
            f"updated={summary.mapping_rows_updated}, cache_hits={summary.cache_hits}, "
            f"source_version={summary.source_version}, "
            f"result_source={summary.cache_source}, job_id={summary.job_id}, "
            f"metadata_lookups={summary.metadata_lookups}, "
            f"refresh_cache={refresh_cache}, "
            f"chunk_size={chunk_size}, chunk_index={chunk_index}"
        )
        return 0 if summary.ambiguous == 0 and summary.unresolved == 0 else 2
    except UniProtMetadataError as exc:
        print(f"UniProt accession resolution failed: metadata_lookup_failures=1, reason={exc}")
        return 3
    finally:
        engine.dispose()


def _run_uniprot_go(sample_limit: int | None) -> int:
    from protein3d.ingestion.uniprot_go import run_go_annotation_ingestion
    from protein3d.metadata.database import build_engine, build_session_factory, session_scope

    settings = get_settings()
    engine = build_engine(settings)
    factory = build_session_factory(engine)
    try:
        with session_scope(factory) as session:
            summary = run_go_annotation_ingestion(session, settings, sample_limit=sample_limit)
        print(
            "UniProt GO ingestion finished: "
            f"proteins={summary.proteins_retrieved}/{summary.proteins_requested}, "
            f"annotations_seen={summary.annotations_seen}, "
            f"inserted={summary.annotations_inserted}, "
            f"unchanged={summary.annotations_unchanged}, failed={summary.proteins_failed}, "
            f"source_version={summary.source_version}"
        )
        return 1 if summary.proteins_failed else 0
    finally:
        engine.dispose()


def _run_string_identity_validate(
    aliases_file: Path,
    expected_aliases_sha256: str,
    output_path: Path,
    sample_limit: int | None,
) -> int:
    from protein3d.ingestion.string_identity_validation import run_identity_validation
    from protein3d.metadata.database import build_engine

    settings = get_settings()
    engine = build_engine(settings)
    try:
        summary = run_identity_validation(
            engine,
            aliases_file=aliases_file,
            expected_aliases_sha256=expected_aliases_sha256,
            output_path=output_path,
            sample_limit=sample_limit,
            timeout_seconds=settings.external_request_timeout_seconds,
        )
        print(
            "STRING identity validation finished: "
            f"cohort={summary.cohort_size}, verified={summary.verified}, "
            f"failed={summary.failed}, not_approved={summary.not_approved}, "
            f"aliases_sha256={summary.aliases_sha256}, report={summary.report_path}"
        )
        return 0 if summary.failed == 0 else 2
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"STRING identity validation failed: {type(exc).__name__}: {exc}")
        return 3
    finally:
        engine.dispose()


def _run_canonical_association_stage(
    crosswalk_dir: Path,
    snapshot_path: Path,
    snapshot_manifest_path: Path,
    sample_limit: int,
    output_dir: Path,
) -> int:
    from protein3d.ingestion.canonical_association_staging import (
        run_canonical_association_staging,
    )

    try:
        summary = run_canonical_association_staging(
            crosswalk_dir=crosswalk_dir,
            snapshot_path=snapshot_path,
            snapshot_manifest_path=snapshot_manifest_path,
            output_dir=output_dir,
            sample_limit=sample_limit,
        )
        print(
            "PP-18 canonical association staging finished: "
            f"input_rows={summary['input_crosswalk_rows']}, "
            f"accepted={summary['accepted_association_rows']}, "
            f"unresolved={summary['unresolved_decision_rows']}, "
            f"output_dir={output_dir}"
        )
        return 0
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"PP-18 canonical association staging failed: {type(exc).__name__}: {exc}")
        return 3


def _run_spark_ingest(
    manifest_uri: str,
    expected_manifest_sha256: str,
    sample_limit: int,
    output_dir: Path,
) -> int:
    from protein3d.ingestion.spark_staging import run_string_spark_staging

    settings = get_settings()
    try:
        summary = run_string_spark_staging(
            settings,
            manifest_uri=manifest_uri,
            expected_manifest_sha256=expected_manifest_sha256,
            output_dir=output_dir,
            sample_limit=sample_limit,
        )
        print(
            "PP-17 Spark staging finished: "
            f"crosswalk_rows={summary.crosswalk_rows}, "
            f"rejected_rows={summary.rejected_rows}, "
            f"output_dir={summary.output_dir}, "
            f"validated_interactions={summary.validated_interactions}, "
            f"alphafold={summary.alphafold}, uniprot={summary.uniprot}, "
            f"go_annotations={summary.go_annotations}"
        )
        return 0
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"PP-17 Spark staging failed: {type(exc).__name__}: {exc}")
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
