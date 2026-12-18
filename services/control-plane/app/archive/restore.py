"""Validated restore of ``.nmx`` engagement archives into another workspace.

Archives are untrusted input: every entry path, declared size, manifest entry
and SHA-256 checksum is validated before anything touches the database.  The
restore creates a *new* engagement in the target workspace and remaps foreign
keys; findings are deduplicated by ``(workspace_id, fingerprint)``.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import re
import uuid
import zipfile
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.archive.builder import ARCHIVE_FORMAT
from app.core.ids import uuid7
from app.domain.enums import (
    AssetSource,
    AssetType,
    CheckpointNodeType,
    EngagementStatus,
    EvidenceCapsuleType,
    FindingStatus,
    OperationMode,
    PlaybookFormat,
    RetestExecutionMode,
    RetestResult,
    Severity,
)
from app.domain.models.engagement import CheckpointNode, Engagement, SideQuestion
from app.domain.models.finding import EvidenceCapsule, Finding, Playbook, RetestRun
from app.domain.models.identity import Workspace
from app.domain.services.finding_service import upsert_asset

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


@dataclass(slots=True)
class RestoreResult:
    """Summary of one restore operation (counts reflect archive records)."""

    engagement_id: uuid.UUID
    name: str
    assets: int
    checkpoints: int
    findings: int
    evidence_capsules: int
    playbooks: int
    side_questions: int
    retests: int
    blobs: int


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


def _load_archive(content: bytes) -> tuple[dict[str, Any], int]:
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
            if declared_total > MAX_ARCHIVE_UNCOMPRESSED_BYTES:
                raise ArchiveError("archive exceeds the uncompressed size limit")
            member_infos[name] = info
        if "manifest.json" not in member_infos:
            raise ArchiveError("archive is missing manifest.json")

        remaining = MAX_ARCHIVE_UNCOMPRESSED_BYTES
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
        blobs = 0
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
            if _BLOB_RE.match(path):
                blobs += 1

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
    return documents, blobs


def _as_dict(value: Any) -> dict[str, Any]:
    return dict(value) if isinstance(value, dict) else {}


def _as_optional_dict(value: Any) -> dict[str, Any] | None:
    return dict(value) if isinstance(value, dict) else None


def _as_str(value: Any, default: str) -> str:
    return value if isinstance(value, str) and value else default


def _as_optional_str(value: Any) -> str | None:
    return value if isinstance(value, str) else None


def _as_int(value: Any, default: int) -> int:
    if isinstance(value, bool):
        return default
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    return default


def _as_optional_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    return None


def _as_optional_float(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return None


def _str_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [item for item in value if isinstance(item, str)]
    return []


def _require_str(document: dict[str, Any], key: str, context: str) -> str:
    value = document.get(key)
    if not isinstance(value, str) or not value:
        raise ArchiveError(f"{context} is missing {key}")
    return value


def _parse_enum[EnumT: StrEnum](
    enum_cls: type[EnumT], value: Any, default: EnumT
) -> EnumT:
    if isinstance(value, str):
        try:
            return enum_cls(value)
        except ValueError:
            return default
    return default


def _require_enum[EnumT: StrEnum](
    enum_cls: type[EnumT], value: Any, field: str
) -> EnumT:
    if isinstance(value, str):
        try:
            return enum_cls(value)
        except ValueError as exc:
            raise ArchiveError(f"invalid {field}") from exc
    raise ArchiveError(f"missing {field}")


async def restore_engagement_archive(
    session: AsyncSession,
    *,
    workspace: Workspace,
    content: bytes,
) -> RestoreResult:
    """Validate ``content`` and insert the archived engagement into ``workspace``."""
    if not isinstance(content, (bytes, bytearray)) or not content:
        raise ArchiveError("archive content is empty")
    documents, blobs = await asyncio.to_thread(_load_archive, bytes(content))

    engagement_doc: dict[str, Any] = documents["data/engagement.json"]
    asset_docs: list[Any] = documents["data/assets.json"]
    checkpoint_docs: list[Any] = documents["data/checkpoints.json"]
    finding_docs: list[Any] = documents["data/findings.json"]
    capsule_docs: list[Any] = documents["data/evidence_capsules.json"]
    playbook_docs: list[Any] = documents["data/playbooks.json"]
    retest_docs: list[Any] = documents["data/retest_runs.json"]
    side_question_docs: list[Any] = documents["data/side_questions.json"]

    source_name = _as_str(engagement_doc.get("name"), "Restored engagement")
    engagement = Engagement(
        id=uuid7(),
        workspace_id=workspace.id,
        name=f"{source_name} (restored)"[:200],
        description=_as_optional_str(engagement_doc.get("description")),
        status=EngagementStatus.DRAFT,
        operation_mode=_parse_enum(
            OperationMode,
            engagement_doc.get("operation_mode"),
            OperationMode.READ_ONLY,
        ),
        runner_selector=_as_dict(engagement_doc.get("runner_selector")),
        safety_policy=_as_dict(engagement_doc.get("safety_policy")),
        source_code_ref=_as_optional_dict(engagement_doc.get("source_code_ref")),
        token_usage=_as_dict(engagement_doc.get("token_usage")),
        terminal_reason=None,
    )
    session.add(engagement)
    await session.flush()

    # --- assets ---------------------------------------------------------
    asset_map: dict[str, uuid.UUID] = {}
    for doc in asset_docs:
        if not isinstance(doc, dict):
            raise ArchiveError("asset entry is malformed")
        old_id = _require_str(doc, "id", "asset")
        identifier = _require_str(doc, "identifier", "asset")
        normalized_host = _as_str(doc.get("normalized_host"), identifier)[:255]
        new_asset_id = await upsert_asset(
            session,
            workspace_id=workspace.id,
            asset_type=_require_enum(
                AssetType, doc.get("asset_type"), "asset_type"
            ),
            identifier=identifier,
            normalized_host=normalized_host,
            source=_parse_enum(
                AssetSource, doc.get("source"), AssetSource.MANUAL
            ),
            tech_stack=_str_list(doc.get("tech_stack")),
            tags=_str_list(doc.get("tags")),
            custom_attrs=_as_dict(doc.get("custom_attrs")),
            risk_score=_as_optional_float(doc.get("risk_score")) or 0.0,
            port=_as_optional_int(doc.get("port")),
        )
        asset_map[old_id] = new_asset_id

    # --- checkpoints (two-pass parent remap) ----------------------------
    checkpoint_map: dict[str, uuid.UUID] = {}
    checkpoint_rows: list[tuple[dict[str, Any], CheckpointNode]] = []
    for doc in checkpoint_docs:
        if not isinstance(doc, dict):
            raise ArchiveError("checkpoint entry is malformed")
        old_id = _require_str(doc, "id", "checkpoint")
        node = CheckpointNode(
            id=uuid7(),
            engagement_id=engagement.id,
            parent_id=None,
            branch_name=_as_str(doc.get("branch_name"), "main")[:120],
            node_type=_parse_enum(
                CheckpointNodeType,
                doc.get("node_type"),
                CheckpointNodeType.PLAN,
            ),
            state_snapshot=_as_dict(doc.get("state_snapshot")),
            payload=_as_dict(doc.get("payload")),
            llm_call_id=None,
        )
        session.add(node)
        checkpoint_map[old_id] = node.id
        checkpoint_rows.append((doc, node))
    if checkpoint_rows:
        await session.flush()
        for doc, node in checkpoint_rows:
            parent_old = doc.get("parent_id")
            if isinstance(parent_old, str) and parent_old in checkpoint_map:
                node.parent_id = checkpoint_map[parent_old]
        await session.flush()

    # --- findings (dedupe by workspace + fingerprint) --------------------
    finding_map: dict[str, uuid.UUID] = {}
    for doc in finding_docs:
        if not isinstance(doc, dict):
            raise ArchiveError("finding entry is malformed")
        old_id = _require_str(doc, "id", "finding")
        fingerprint = _require_str(doc, "fingerprint", "finding")[:64]
        old_asset = doc.get("asset_id")
        mapped_asset_id = (
            asset_map.get(old_asset) if isinstance(old_asset, str) else None
        )
        if mapped_asset_id is None:
            continue
        existing = await session.scalar(
            select(Finding.id).where(
                Finding.workspace_id == workspace.id,
                Finding.fingerprint == fingerprint,
            )
        )
        if existing is not None:
            finding_map[old_id] = existing
            continue
        old_checkpoint = doc.get("checkpoint_node_id")
        checkpoint_id = (
            checkpoint_map.get(old_checkpoint)
            if isinstance(old_checkpoint, str)
            else None
        )
        finding = Finding(
            id=uuid7(),
            workspace_id=workspace.id,
            engagement_id=engagement.id,
            asset_id=mapped_asset_id,
            checkpoint_node_id=checkpoint_id,
            fingerprint=fingerprint,
            title=_require_str(doc, "title", "finding")[:300],
            vuln_class=_as_str(doc.get("vuln_class"), "UNKNOWN")[:80],
            severity=_parse_enum(Severity, doc.get("severity"), Severity.INFO),
            cvss_score=_as_optional_float(doc.get("cvss_score")),
            status=_parse_enum(
                FindingStatus, doc.get("status"), FindingStatus.TRIAGING
            ),
            description_md=_as_optional_str(doc.get("description_md")),
            remediation_md=_as_optional_str(doc.get("remediation_md")),
            code_location=_as_optional_dict(doc.get("code_location")),
        )
        session.add(finding)
        finding_map[old_id] = finding.id
    if finding_map:
        await session.flush()

    # --- side questions --------------------------------------------------
    side_questions = 0
    for doc in side_question_docs:
        if not isinstance(doc, dict):
            raise ArchiveError("side question entry is malformed")
        old_checkpoint = doc.get("checkpoint_node_id")
        checkpoint_id = (
            checkpoint_map.get(old_checkpoint)
            if isinstance(old_checkpoint, str)
            else None
        )
        session.add(
            SideQuestion(
                id=uuid7(),
                workspace_id=workspace.id,
                engagement_id=engagement.id,
                checkpoint_node_id=checkpoint_id,
                asked_by_user_id=None,
                question_md=_require_str(doc, "question_md", "side question"),
                answer_md=_as_optional_str(doc.get("answer_md")),
                llm_call_id=None,
            )
        )
        side_questions += 1

    # --- evidence capsules ----------------------------------------------
    capsule_map: dict[str, uuid.UUID] = {}
    for doc in capsule_docs:
        if not isinstance(doc, dict):
            raise ArchiveError("evidence capsule entry is malformed")
        old_id = _require_str(doc, "id", "evidence capsule")
        old_finding = doc.get("finding_id")
        new_finding_id = (
            finding_map.get(old_finding)
            if isinstance(old_finding, str)
            else None
        )
        if new_finding_id is None:
            continue
        capsule = EvidenceCapsule(
            id=uuid7(),
            finding_id=new_finding_id,
            capsule_type=_parse_enum(
                EvidenceCapsuleType,
                doc.get("capsule_type"),
                EvidenceCapsuleType.HTTP_TRAFFIC,
            ),
            s3_object_key=_as_str(
                doc.get("s3_object_key"), "restored/unknown"
            )[:512],
            sha256_checksum=_as_str(doc.get("sha256_checksum"), "")[:64],
            summary_meta=_as_dict(doc.get("summary_meta")),
        )
        session.add(capsule)
        capsule_map[old_id] = capsule.id

    # --- playbooks (one per finding; skip when already present) ---------
    playbook_map: dict[str, uuid.UUID] = {}
    for doc in playbook_docs:
        if not isinstance(doc, dict):
            raise ArchiveError("playbook entry is malformed")
        old_id = _require_str(doc, "id", "playbook")
        old_finding = doc.get("finding_id")
        new_finding_id = (
            finding_map.get(old_finding)
            if isinstance(old_finding, str)
            else None
        )
        if new_finding_id is None:
            continue
        existing_playbook = await session.scalar(
            select(Playbook.id).where(Playbook.finding_id == new_finding_id)
        )
        if existing_playbook is not None:
            playbook_map[old_id] = existing_playbook
            continue
        playbook = Playbook(
            id=uuid7(),
            workspace_id=workspace.id,
            finding_id=new_finding_id,
            format=_parse_enum(
                PlaybookFormat, doc.get("format"), PlaybookFormat.NEMESIS_YAML
            ),
            script_content=_as_str(doc.get("script_content"), ""),
            version=max(_as_int(doc.get("version"), 1), 1),
            is_verified=False,
            last_run_status=None,
        )
        session.add(playbook)
        playbook_map[old_id] = playbook.id
    await session.flush()

    # --- retest runs -----------------------------------------------------
    retests = 0
    for doc in retest_docs:
        if not isinstance(doc, dict):
            raise ArchiveError("retest run entry is malformed")
        old_finding = doc.get("finding_id")
        new_finding_id = (
            finding_map.get(old_finding)
            if isinstance(old_finding, str)
            else None
        )
        if new_finding_id is None:
            continue
        old_playbook = doc.get("playbook_id")
        old_capsule = doc.get("evidence_capsule_id")
        session.add(
            RetestRun(
                id=uuid7(),
                finding_id=new_finding_id,
                playbook_id=(
                    playbook_map.get(old_playbook)
                    if isinstance(old_playbook, str)
                    else None
                ),
                execution_mode=_parse_enum(
                    RetestExecutionMode,
                    doc.get("execution_mode"),
                    RetestExecutionMode.DETERMINISTIC_PLAYBOOK,
                ),
                result=_parse_enum(
                    RetestResult, doc.get("result"), RetestResult.INCONCLUSIVE
                ),
                token_cost=max(_as_int(doc.get("token_cost"), 0), 0),
                evidence_capsule_id=(
                    capsule_map.get(old_capsule)
                    if isinstance(old_capsule, str)
                    else None
                ),
                triggered_by_user_id=None,
            )
        )
        retests += 1
    await session.flush()

    return RestoreResult(
        engagement_id=engagement.id,
        name=engagement.name,
        assets=len(asset_map),
        checkpoints=len(checkpoint_rows),
        findings=len(finding_map),
        evidence_capsules=len(capsule_map),
        playbooks=len(playbook_map),
        side_questions=side_questions,
        retests=retests,
        blobs=blobs,
    )
