"""Archive parsing and validation helpers for ``.nmx`` restore.

Kept separate from :mod:`app.archive.restore` so each module stays focused
(and under the 600-line file limit): this module validates untrusted ZIP
input and returns parsed JSON documents plus ``blobs/<sha256>`` bytes.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import zipfile
from typing import Any

from app.archive.builder import ARCHIVE_FORMAT

MAX_ARCHIVE_ENTRIES = 4000
MAX_ARCHIVE_UNCOMPRESSED_BYTES = 256 * 1024 * 1024

_DATA_FILE_NAMES: tuple[str, ...] = (
    "data/engagement.json",
    "data/assets.json",
    "data/checkpoints.json",
    "data/findings.json",
    "data/evidence_capsules.json",
    "data/playbooks.json",
    "data/retest_runs.json",
    "data/side_questions.json",
    "data/audit_logs.json",
)
_DATA_RE = re.compile(r"^data/[a-z_]+\.json$")
_BLOB_RE = re.compile(r"^blobs/[0-9a-f]{64}$")
_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
_READ_CHUNK = 64 * 1024


class ArchiveError(ValueError):
    """Raised when archive bytes are malformed, tampered with or unsafe."""


def _is_allowed_name(name: str) -> bool:
    if not name or name.startswith("/") or "\\" in name or "\x00" in name:
        return False
    if ".." in name.split("/"):
        return False
    if name == "manifest.json":
        return True
    return bool(_DATA_RE.match(name) or _BLOB_RE.match(name))


def _read_member(zf: zipfile.ZipFile, info: zipfile.ZipInfo, budget: int) -> bytes:
    chunks: list[bytes] = []
    total = 0
    with zf.open(info, "r") as handle:
        while True:
            chunk = handle.read(_READ_CHUNK)
            if not chunk:
                break
            total += len(chunk)
            if total > budget:
                raise ArchiveError("archive entry exceeds the size limit")
            chunks.append(chunk)
    return b"".join(chunks)


def _load_archive(
    content: bytes, *, max_uncompressed_bytes: int | None = None
) -> tuple[dict[str, Any], dict[str, bytes]]:
    limit = (
        MAX_ARCHIVE_UNCOMPRESSED_BYTES
        if max_uncompressed_bytes is None
        else max_uncompressed_bytes
    )
    try:
        archive = zipfile.ZipFile(io.BytesIO(content))
    except (zipfile.BadZipFile, OSError, ValueError) as exc:
        raise ArchiveError("archive is not a valid zip file") from exc
    with archive:
        infos = archive.infolist()
        if not infos:
            raise ArchiveError("archive is empty")
        if len(infos) > MAX_ARCHIVE_ENTRIES:
            raise ArchiveError("archive has too many entries")
        member_infos: dict[str, zipfile.ZipInfo] = {}
        declared_total = 0
        for info in infos:
            name = info.filename
            if name in member_infos:
                raise ArchiveError("archive contains duplicate entries")
            if not _is_allowed_name(name):
                raise ArchiveError("archive entry path is not allowed")
            declared_total += int(info.file_size)
            if declared_total > limit:
                raise ArchiveError("archive exceeds the uncompressed size limit")
            member_infos[name] = info
        if "manifest.json" not in member_infos:
            raise ArchiveError("archive is missing manifest.json")

        remaining = limit
        manifest_raw = _read_member(archive, member_infos["manifest.json"], remaining)
        remaining -= len(manifest_raw)
        try:
            manifest: Any = json.loads(manifest_raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ArchiveError("archive manifest is not valid JSON") from exc
        if not isinstance(manifest, dict):
            raise ArchiveError("archive manifest is malformed")
        if manifest.get("format") != ARCHIVE_FORMAT:
            raise ArchiveError("unsupported archive format")
        files = manifest.get("files")
        if not isinstance(files, list):
            raise ArchiveError("archive manifest is missing the file list")
        manifest_files: dict[str, dict[str, Any]] = {}
        for entry in files:
            if not isinstance(entry, dict):
                raise ArchiveError("archive manifest entry is malformed")
            path = entry.get("path")
            digest = entry.get("sha256")
            if (
                not isinstance(path, str)
                or not isinstance(digest, str)
                or not _HEX64_RE.match(digest)
            ):
                raise ArchiveError("archive manifest entry is malformed")
            if path == "manifest.json" or not _is_allowed_name(path):
                raise ArchiveError("archive manifest references a disallowed path")
            if path in manifest_files:
                raise ArchiveError("archive manifest lists a file twice")
            manifest_files[path] = entry
        if set(member_infos) != set(manifest_files) | {"manifest.json"}:
            raise ArchiveError("archive entries do not match the manifest")
        for required in _DATA_FILE_NAMES:
            if required not in manifest_files:
                raise ArchiveError(f"archive is missing {required}")

        raw_by_path: dict[str, bytes] = {}
        for path, info in member_infos.items():
            if path == "manifest.json":
                continue
            data = _read_member(archive, info, remaining)
            remaining -= len(data)
            entry = manifest_files[path]
            if hashlib.sha256(data).hexdigest() != entry["sha256"]:
                raise ArchiveError(f"checksum mismatch for {path}")
            expected_size = entry.get("size")
            if isinstance(expected_size, int) and expected_size != len(data):
                raise ArchiveError(f"size mismatch for {path}")
            raw_by_path[path] = data

    documents: dict[str, Any] = {}
    for name in _DATA_FILE_NAMES:
        try:
            documents[name] = json.loads(raw_by_path[name].decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ArchiveError(f"{name} is not valid JSON") from exc
    if not isinstance(documents["data/engagement.json"], dict):
        raise ArchiveError("engagement document is malformed")
    for name in _DATA_FILE_NAMES[1:]:
        if not isinstance(documents[name], list):
            raise ArchiveError(f"{name} is malformed")
    blob_bytes: dict[str, bytes] = {
        path[len("blobs/") :]: raw_by_path[path]
        for path in raw_by_path
        if _BLOB_RE.match(path)
    }
    return documents, blob_bytes


