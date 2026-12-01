# Shared ingestion contract (PP-16)

This document defines the common boundary for source crawlers. Source-specific
adapters remain responsible for retrieval and domain semantics; they must not
silently discard source records or invent internal protein identities.

## Raw object layout

New immutable source objects use this key layout:

```text
raw/{source}/version={source_version}/date={YYYY-MM-DD}/{logical_name}-{sha256[:16]}.{ext}
```

- `source` and `source_version` are sanitized path segments.
- Date is the UTC retrieval date.
- The digest suffix makes changed bytes produce a different key instead of
  overwriting an earlier source snapshot.
- The configured S3 artifact prefix is applied by `S3ArtifactStorage`; database
  URIs remain `s3://{bucket}/{prefix}/{object_key}`.
- Existing AlphaFold object keys remain stable for compatibility with the
  already-published PP-13/PP-21 manifests. New adapters should use
  `build_raw_object_key`; any migration of old keys requires a separate plan.

## Manifest

New source manifests use JSON Lines (one JSON object per line), UTF-8, sorted
keys, compact separators, and a trailing newline. The versioned envelope is
`IngestionManifestRecord` (`schema_version=1.0`) and carries:

- source and source release/version;
- retrieval timestamp and source parameters;
- raw object key/URI, content type, byte size and checksum algorithm/digest;
- stable source record key, status and machine-readable reason codes;
- optional source metadata.

Statuses are `raw`, `validated`, `rejected`, and `quarantined`. Rejected and
quarantined records require reason codes. The generic JSONL writer also accepts
legacy mapping records so PP-13 output remains readable by PP-21 while adopting
canonical serialization and flush behavior.

## Validation

Use `RecordValidator` for required fields, runtime types, numeric bounds,
allowed values, and referential checks. Each issue has a stable reason code and
a disposition:

- `reject`: record violates a hard source/data contract;
- `quarantine`: record is syntactically usable but cannot safely resolve;
- `warning`: preserve the record and report the non-fatal issue.

A `QualityReport` aggregates accepted, rejected, quarantined and warning counts
plus reason-code frequencies. Duplicate stable keys are reported by
`find_duplicate_keys`; callers retain the original rows and decide whether the
duplicate is an exact replay or a conflicting source observation.

## Integrity and retry behavior

Use `atomic_write_chunks` for local downloads: it streams to a sibling
`.part` file, enforces optional byte limits, calculates SHA-256, fsyncs and
atomically replaces the destination only after a complete non-empty write.
Use `verify_file_integrity` before upload or after readback when expected
metadata is available. Object-store adapters must continue to verify HEAD size
and GET checksum before committing artifact metadata.

Manifests are append-only. A retry may append another observation; it must not
rewrite a previous source snapshot. Stable object keys and database uniqueness
constraints provide idempotency, while run/job IDs preserve execution lineage.

## Compatibility and handoff

PP-13's established AlphaFold object-key layout and existing manifest fields are
kept unchanged in this task because PP-21 consumes those fields. The crawler's
manifest line writer is routed through the shared JSONL serializer. PP-14 and
later crawlers should emit the versioned envelope and use the raw-zone helper.
