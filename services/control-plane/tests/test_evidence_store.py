"""Tests for evidence storage backends (local + real MinIO when reachable)."""

from __future__ import annotations

import hashlib
import os
import socket
import uuid
from pathlib import Path

import pytest

from app.core.config import Settings
from app.infra.evidence_store import (
    LocalEvidenceStore,
    S3EvidenceStore,
    create_evidence_store,
    evidence_object_key,
)


def _minio_reachable(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=0.5):
            return True
    except OSError:
        return False


def test_evidence_object_key_is_path_safe() -> None:
    key = evidence_object_key("../../eng / weird", "ev/../id")
    assert ".." not in key
    assert "/" in key and key.endswith(".gz")
    assert not key.startswith("/")


async def test_local_store_roundtrip_and_traversal_blocked(tmp_path: Path) -> None:
    store = LocalEvidenceStore(str(tmp_path / "evidence"))
    data = b"gzip-bytes"
    key = evidence_object_key("eng-1", "ev-1")
    await store.put(
        key, data, "application/gzip+http", hashlib.sha256(data).hexdigest()
    )
    assert await store.get(key) == data
    with pytest.raises(ValueError):
        await store.get("../escape.txt")
    with pytest.raises(ValueError):
        await store.put("../../escape.txt", b"x", "text/plain", "")


def test_create_evidence_store_factory(tmp_path: Path) -> None:
    local_store = create_evidence_store(
        Settings(
            evidence_backend="local", evidence_local_dir=str(tmp_path / "local")
        )
    )
    assert isinstance(local_store, LocalEvidenceStore)
    s3_store = create_evidence_store(Settings(evidence_backend="s3"))
    assert isinstance(s3_store, S3EvidenceStore)


async def test_s3_evidence_store_roundtrip_with_minio() -> None:
    settings = Settings()
    host_port = settings.s3_endpoint.split("://", 1)[-1]
    host, port_str = host_port.split(":")
    if not _minio_reachable(host, int(port_str)):
        pytest.skip(
            "MinIO is not reachable; start it with docker compose up -d minio minio-init"
        )
    store = S3EvidenceStore(
        endpoint=host_port,
        access_key=settings.s3_access_key,
        secret_key=settings.s3_secret_key,
        bucket=settings.s3_bucket,
    )
    evidence_id = f"ev-minio-{uuid.uuid4()}"
    key = evidence_object_key("eng-minio", evidence_id)
    data = os.urandom(4096)
    digest = hashlib.sha256(data).hexdigest()
    stored_key = await store.put(key, data, "application/gzip+http", digest)
    assert stored_key == key
    assert await store.get(key) == data
