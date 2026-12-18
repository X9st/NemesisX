"""Evidence capsule storage: local filesystem or S3-compatible MinIO."""

from __future__ import annotations

import asyncio
import io
import re
from pathlib import Path
from typing import Protocol
from urllib.parse import urlsplit

from app.core.config import Settings

_SAFE_SEGMENT = re.compile(r"[^A-Za-z0-9._-]+")


def _safe_segment(value: str) -> str:
    cleaned = _SAFE_SEGMENT.sub("_", value.strip()).replace("..", "_")
    return cleaned.strip("._") or "unnamed"


def evidence_object_key(engagement_id: str, evidence_id: str) -> str:
    """Deterministic, path-safe S3 object key for an evidence capsule."""
    return f"{_safe_segment(engagement_id)}/{_safe_segment(evidence_id)}.gz"


class EvidenceStore(Protocol):
    """Minimal object-store contract used by UploadEvidence."""

    async def put(
        self, object_key: str, data: bytes, content_type: str, sha256_hex: str
    ) -> str: ...

    async def get(self, object_key: str) -> bytes: ...


class LocalEvidenceStore:
    """Development/test backend writing capsules under a local directory."""

    def __init__(self, base_dir: str) -> None:
        self._base = Path(base_dir)
        self._base.mkdir(parents=True, exist_ok=True)

    @property
    def base_dir(self) -> Path:
        return self._base

    def _resolve(self, object_key: str) -> Path:
        base = self._base.resolve()
        candidate = (self._base / object_key).resolve()
        if candidate != base and base not in candidate.parents:
            raise ValueError("object key escapes the evidence directory")
        return candidate

    async def put(
        self, object_key: str, data: bytes, content_type: str, sha256_hex: str
    ) -> str:
        del content_type, sha256_hex

        def _write() -> str:
            path = self._resolve(object_key)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            return object_key

        return await asyncio.to_thread(_write)

    async def get(self, object_key: str) -> bytes:
        def _read() -> bytes:
            return self._resolve(object_key).read_bytes()

        return await asyncio.to_thread(_read)


class S3EvidenceStore:
    """MinIO / S3-compatible evidence store backed by the minio SDK."""

    def __init__(
        self,
        *,
        endpoint: str,
        access_key: str,
        secret_key: str,
        bucket: str,
        secure: bool = False,
    ) -> None:
        from minio import Minio

        self._client = Minio(
            endpoint,
            access_key=access_key,
            secret_key=secret_key,
            secure=secure,
        )
        self._bucket = bucket

    def _ensure_bucket(self) -> None:
        from minio.error import S3Error

        if self._client.bucket_exists(self._bucket):
            return
        try:
            self._client.make_bucket(self._bucket)
        except S3Error as exc:
            if exc.code not in {"BucketAlreadyOwnedByYou", "BucketAlreadyExists"}:
                raise

    async def put(
        self, object_key: str, data: bytes, content_type: str, sha256_hex: str
    ) -> str:
        def _upload() -> str:
            self._ensure_bucket()
            self._client.put_object(
                self._bucket,
                object_key,
                io.BytesIO(data),
                length=len(data),
                content_type=content_type,
                metadata={"x-amz-meta-sha256": sha256_hex},
            )
            return object_key

        return await asyncio.to_thread(_upload)

    async def get(self, object_key: str) -> bytes:
        def _download() -> bytes:
            response = self._client.get_object(self._bucket, object_key)
            try:
                return response.read()
            finally:
                response.close()
                response.release_conn()

        return await asyncio.to_thread(_download)


def create_evidence_store(settings: Settings) -> EvidenceStore:
    """Build the configured evidence backend (local fallback or MinIO/S3)."""
    if settings.evidence_backend.strip().lower() == "local":
        return LocalEvidenceStore(settings.evidence_local_dir)

    raw = settings.s3_endpoint.strip()
    parsed = urlsplit(raw if "://" in raw else f"http://{raw}")
    endpoint = parsed.netloc or raw
    secure = parsed.scheme == "https"
    return S3EvidenceStore(
        endpoint=endpoint,
        access_key=settings.s3_access_key,
        secret_key=settings.s3_secret_key,
        bucket=settings.s3_bucket,
        secure=secure,
    )
