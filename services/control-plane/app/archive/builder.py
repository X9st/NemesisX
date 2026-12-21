"""Deterministic, sanitized ``.nmx`` engagement archive builder."""

from __future__ import annotations

import hashlib
import io
import json
import re
import uuid
import zipfile
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import inspect as sa_inspect
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.archive.sanitize import sanitize_headers, sanitize_obj
from app.domain.models.asset import Asset
from app.domain.models.audit import AuditLog
from app.domain.models.engagement import CheckpointNode, Engagement, SideQuestion
from app.domain.models.finding import EvidenceCapsule, Finding, Playbook, RetestRun
from app.domain.models.identity import Workspace
from app.domain.services.finding_report import (
    build_finding_report_markdown,
    request_from_capsule_meta,
)
from app.infra.evidence_store import EvidenceStore

ARCHIVE_FORMAT = "nemesisx-archive/1"

_MAX_AUDIT_LOGS = 2000
_FIXED_ZIP_TIME = (2020, 1, 1, 0, 0, 0)
_FILE_MODE = 0o644
_REDACTION_NOTE = (
    "Sensitive headers, credentials and tokens are replaced with [REDACTED]"
)


@dataclass(slots=True)
class ArchiveBundle:
    """In-memory ``.nmx`` archive and its metadata."""

    filename: str
    content: bytes
    manifest: dict[str, Any]
    sha256: str


def _json_bytes(document: Any) -> bytes:
    return json.dumps(
        document,
        sort_keys=True,
        default=str,
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")


def _to_json_value(value: Any) -> Any:
    if isinstance(value, StrEnum):
        return value.value
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, Mapping):
        return {str(key): _to_json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_to_json_value(item) for item in value]
    return value


def _dump(document: Any) -> dict[str, Any]:
    """Serialize one ORM row to a sanitized JSON-compatible dict."""
    mapper = sa_inspect(document.__class__)
    payload: dict[str, Any] = {}
    for attr in mapper.column_attrs:
        payload[attr.key] = _to_json_value(getattr(document, attr.key))
    sanitized: dict[str, Any] = sanitize_obj(payload)
    return sanitized


def _dump_list(rows: list[Any]) -> list[dict[str, Any]]:
    return [_dump(row) for row in rows]


_SENSITIVE_HEADER_RE = re.compile(
    r"(?i)\b((?:proxy-)?authorization|cookie|x-api-key|x-auth-token)\s*:\s*[^\r\n'\"`]+"
)


def _redact_report(report: str) -> str:
    redacted = _SENSITIVE_HEADER_RE.sub(r"\1: [REDACTED]", report)
    return str(sanitize_obj(redacted))


def _finding_docs(
    findings: list[Finding], capsules: list[EvidenceCapsule]
) -> list[dict[str, Any]]:
    requests: dict[uuid.UUID, dict[str, Any]] = {}
    for capsule in capsules:
        meta = capsule.summary_meta if isinstance(capsule.summary_meta, dict) else {}
        request = request_from_capsule_meta(meta)
        if request is not None:
            sanitized_request = dict(request)
            sanitized_request["headers"] = sanitize_headers(request.get("headers") or {})
            requests[capsule.finding_id] = sanitized_request
    docs: list[dict[str, Any]] = []
    for finding in findings:
        doc = _dump(finding)
        report = build_finding_report_markdown(
            finding, evidence_request=requests.get(finding.id)
        )
        doc["report_md"] = _redact_report(report)
        docs.append(doc)
    return docs


def _write_zip(entries: list[tuple[str, bytes]]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(
        buffer, "w", compression=zipfile.ZIP_DEFLATED
    ) as archive:
        for name, payload in entries:
            info = zipfile.ZipInfo(name, date_time=_FIXED_ZIP_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 3
            info.external_attr = _FILE_MODE << 16
            archive.writestr(info, payload)
    return buffer.getvalue()


async def build_engagement_archive(
    session: AsyncSession,
    *,
    engagement: Engagement,
    workspace: Workspace,
    evidence_store: EvidenceStore | None = None,
) -> ArchiveBundle:
    """Collect, sanitize and deterministically zip one engagement's data."""
    if engagement.workspace_id != workspace.id:
        raise ValueError("engagement does not belong to the given workspace")

    checkpoints = list(
        (
            await session.scalars(
                select(CheckpointNode)
                .where(CheckpointNode.engagement_id == engagement.id)
                .order_by(
                    CheckpointNode.created_at.asc(), CheckpointNode.id.asc()
                )
            )
        ).all()
    )
    findings = list(
        (
            await session.scalars(
                select(Finding)
                .where(
                    Finding.engagement_id == engagement.id,
                    Finding.workspace_id == workspace.id,
                    Finding.deleted_at.is_(None),
                )
                .order_by(Finding.created_at.asc(), Finding.id.asc())
            )
        ).all()
    )
    finding_ids = [finding.id for finding in findings]
    asset_ids = list({finding.asset_id for finding in findings})

    assets: list[Asset] = []
    if asset_ids:
        assets = list(
            (
                await session.scalars(
                    select(Asset)
                    .where(
                        Asset.workspace_id == workspace.id,
                        Asset.id.in_(asset_ids),
                    )
                    .order_by(Asset.created_at.asc(), Asset.id.asc())
                )
            ).all()
        )
    capsules: list[EvidenceCapsule] = []
    playbooks: list[Playbook] = []
    retest_runs: list[RetestRun] = []
    if finding_ids:
        capsules = list(
            (
                await session.scalars(
                    select(EvidenceCapsule)
                    .where(EvidenceCapsule.finding_id.in_(finding_ids))
                    .order_by(
                        EvidenceCapsule.created_at.asc(),
                        EvidenceCapsule.id.asc(),
                    )
                )
            ).all()
        )
        playbooks = list(
            (
                await session.scalars(
                    select(Playbook)
                    .where(
                        Playbook.workspace_id == workspace.id,
                        Playbook.finding_id.in_(finding_ids),
                        Playbook.deleted_at.is_(None),
                    )
                    .order_by(Playbook.created_at.asc(), Playbook.id.asc())
                )
            ).all()
        )
        retest_runs = list(
            (
                await session.scalars(
                    select(RetestRun)
                    .where(RetestRun.finding_id.in_(finding_ids))
                    .order_by(
                        RetestRun.created_at.asc(), RetestRun.id.asc()
                    )
                )
            ).all()
        )
    side_questions = list(
        (
            await session.scalars(
                select(SideQuestion)
                .where(
                    SideQuestion.engagement_id == engagement.id,
                    SideQuestion.workspace_id == workspace.id,
                )
                .order_by(
                    SideQuestion.created_at.asc(), SideQuestion.id.asc()
                )
            )
        ).all()
    )
    resource_ids = {str(engagement.id)}
    resource_ids.update(str(finding.id) for finding in findings)
    resource_ids.update(str(checkpoint.id) for checkpoint in checkpoints)
    resource_ids.update(str(playbook.id) for playbook in playbooks)
    audit_logs = list(
        (
            await session.scalars(
                select(AuditLog)
                .where(
                    AuditLog.workspace_id == workspace.id,
                    AuditLog.resource_id.in_(resource_ids),
                )
                .order_by(AuditLog.created_at.asc(), AuditLog.id.asc())
                .limit(_MAX_AUDIT_LOGS)
            )
        ).all()
    )

    data_files: dict[str, bytes] = {
        "data/engagement.json": _json_bytes(_dump(engagement)),
        "data/assets.json": _json_bytes(_dump_list(assets)),
        "data/checkpoints.json": _json_bytes(_dump_list(checkpoints)),
        "data/findings.json": _json_bytes(_finding_docs(findings, capsules)),
        "data/evidence_capsules.json": _json_bytes(_dump_list(capsules)),
        "data/playbooks.json": _json_bytes(_dump_list(playbooks)),
        "data/retest_runs.json": _json_bytes(_dump_list(retest_runs)),
        "data/side_questions.json": _json_bytes(_dump_list(side_questions)),
        "data/audit_logs.json": _json_bytes(_dump_list(audit_logs)),
    }

    blob_files: dict[str, bytes] = {}
    skipped_blobs = 0
    if evidence_store is not None:
        for capsule in capsules:
            key = capsule.s3_object_key
            if not key or key.startswith("runner://"):
                continue
            try:
                data = await evidence_store.get(key)
            except Exception:
                skipped_blobs += 1
                continue
            digest = hashlib.sha256(data).hexdigest()
            if digest != capsule.sha256_checksum:
                skipped_blobs += 1
                continue
            blob_files[f"blobs/{digest}"] = data

    all_files: dict[str, bytes] = {**data_files, **blob_files}
    manifest: dict[str, Any] = {
        "format": ARCHIVE_FORMAT,
        "created_at": datetime.now(UTC).isoformat(),
        "engagement_id": str(engagement.id),
        "engagement_name": engagement.name,
        "workspace": {
            "id": str(workspace.id),
            "slug": workspace.slug,
            "name": workspace.name,
        },
        "counts": {
            "checkpoints": len(checkpoints),
            "findings": len(findings),
            "assets": len(assets),
            "evidence_capsules": len(capsules),
            "playbooks": len(playbooks),
            "retest_runs": len(retest_runs),
            "side_questions": len(side_questions),
            "audit_logs": len(audit_logs),
            "blobs": len(blob_files),
        },
        "files": [
            {
                "path": name,
                "sha256": hashlib.sha256(payload).hexdigest(),
                "size": len(payload),
            }
            for name, payload in sorted(all_files.items())
        ],
        "redaction": {"applied": True, "note": _REDACTION_NOTE},
        "skipped_blobs": skipped_blobs,
    }

    entries: list[tuple[str, bytes]] = [
        ("manifest.json", _json_bytes(manifest))
    ]
    entries.extend(
        (name, data_files[name]) for name in sorted(data_files)
    )
    entries.extend(
        (name, blob_files[name]) for name in sorted(blob_files)
    )
    content = _write_zip(entries)
    return ArchiveBundle(
        filename=f"nemesisx-engagement-{engagement.id}.nmx",
        content=content,
        manifest=manifest,
        sha256=hashlib.sha256(content).hexdigest(),
    )
