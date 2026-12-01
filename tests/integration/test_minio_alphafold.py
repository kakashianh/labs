"""Live MinIO integration test for bucket creation, upload, and readback."""

import hashlib
import time
from datetime import UTC, datetime
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

import pytest
from testcontainers.core.container import DockerContainer  # type: ignore[import-untyped]

from protein3d.ingestion.manifest import (
    IngestionManifestRecord,
    JsonlManifestWriter,
    ManifestStatus,
    parse_jsonl_manifest,
)
from protein3d.ingestion.minio_storage import MinioObjectStore
from protein3d.ingestion.raw_zone import build_raw_object_key
from protein3d.metadata.storage import S3ArtifactStorage


@pytest.mark.integration
def test_minio_bucket_upload_head_and_streaming_readback(tmp_path: Path) -> None:
    username = "protein3dtest"
    password = "protein3d-test-secret"
    image = "soldevelo/minio:2026.7.17"
    container = (
        DockerContainer(image)
        .with_exposed_ports(9000)
        .with_env("MINIO_ROOT_USER", username)
        .with_env("MINIO_ROOT_PASSWORD", password)
    )
    with container as minio:
        host = minio.get_container_host_ip()
        port = int(minio.get_exposed_port(9000))

        deadline = time.monotonic() + 60
        health_url = f"http://{host}:{port}/minio/health/ready"
        while True:
            try:
                with urlopen(health_url, timeout=2) as response:
                    if response.status == 200:
                        break
            except (OSError, URLError):
                if time.monotonic() >= deadline:
                    raise TimeoutError("MinIO did not become ready within 60 seconds") from None
                time.sleep(1)

        store = MinioObjectStore(
            endpoint=f"{host}:{port}",
            bucket="protein3d-test",
            access_key=username,
            secret_key=password,
            timeout_seconds=10,
        )
        store.ensure_bucket()

        payload = b"data_AF-Q9Y261-F1\n#\n" + b"ATOM " * 10000
        source = tmp_path / "model.cif"
        source.write_bytes(payload)
        checksum = hashlib.sha256(payload).hexdigest()
        key = "artifacts/alphafold/test/model.cif"
        store.put_file(key, source, "chemical/x-cif", checksum)

        assert store.head_object(key) == len(payload)
        readback = tmp_path / "readback.cif"
        readback_size, readback_checksum = store.get_file(key, readback)
        assert readback_size == len(payload)
        assert readback_checksum == checksum
        assert readback.read_bytes() == payload

        raw_key = build_raw_object_key(
            source="string",
            source_version="12.5",
            retrieved_on=datetime.now(UTC).date(),
            logical_name="human-interactions",
            checksum=checksum,
            extension="tsv",
        )
        raw_uri = S3ArtifactStorage("protein3d-test").uri_for(raw_key)
        store.put_file(
            f"artifacts/{raw_key}",
            source,
            "text/tab-separated-values",
            checksum,
        )
        assert store.head_object(f"artifacts/{raw_key}") == len(payload)

        manifest_path = tmp_path / "manifests" / "string.jsonl"
        manifest_record = IngestionManifestRecord(
            source="string",
            source_version="12.5",
            status=ManifestStatus.RAW,
            retrieved_at=datetime.now(UTC).isoformat(),
            object_key=raw_key,
            object_uri=raw_uri,
            checksum=checksum,
            checksum_algorithm="sha256",
            size_bytes=len(payload),
            content_type="text/tab-separated-values",
            source_parameters={"taxon_id": 9606},
        )
        with JsonlManifestWriter(manifest_path) as writer:
            writer.write(manifest_record)
        manifest_rows = parse_jsonl_manifest(manifest_path)
        assert len(manifest_rows) == 1
        assert manifest_rows[0]["object_key"] == raw_key
        assert manifest_rows[0]["object_uri"] == raw_uri
