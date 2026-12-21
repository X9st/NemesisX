"""Engagement attachment upload endpoint for the workbench command input."""

from __future__ import annotations

import hashlib
import uuid
from typing import Any

from fastapi import APIRouter, Depends, File, Request, UploadFile, status

from app.api.deps import (
    EngagementContext,
    get_client_ip,
    get_engine,
    require_engagement_permission,
)
from app.core.envelope import envelope
from app.core.errors import BadRequestError, ConflictError
from app.core.ids import uuid7
from app.core.rbac import Permission
from app.core.request_context import get_request_id
from app.domain.enums import EngagementStatus
from app.domain.models.engagement import EngagementAttachment
from app.domain.schemas import EngagementAttachmentOut, Envelope
from app.domain.services.audit_service import record_audit
from app.infra.evidence_store import create_evidence_store

engagement_router = APIRouter(prefix="/engagements", tags=["engagements"])

# Only self-contained context files are accepted; executables/scripts are not.
ALLOWED_EXTENSIONS: tuple[str, ...] = (
    ".txt",
    ".json",
    ".yaml",
    ".yml",
    ".md",
    ".har",
    ".png",
    ".jpg",
    ".jpeg",
    ".zip",
    ".csv",
    ".xml",
    ".log",
)
_TEXT_EXTENSIONS: frozenset[str] = frozenset(
    {".txt", ".json", ".yaml", ".yml", ".md", ".har", ".csv", ".xml", ".log"}
)
_MAX_FILENAME_CHARS = 200


def _sanitize_filename(raw: str | None) -> str:
    """Strip any path component and control characters from a client filename."""
    candidate = (raw or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
    candidate = "".join(ch for ch in candidate if ch.isprintable()).strip().strip(".")
    return candidate


def _extension_of(filename: str) -> str:
    return ("." + filename.rsplit(".", 1)[-1].lower()) if "." in filename else ""


def _validate_and_trim_filename(raw: str | None) -> tuple[str, str]:
    name = _sanitize_filename(raw)
    ext = _extension_of(name)
    if not name or ext not in ALLOWED_EXTENSIONS:
        supported = " ".join(ALLOWED_EXTENSIONS)
        raise BadRequestError(f"不支持的附件格式，仅支持: {supported}")
    if len(name) > _MAX_FILENAME_CHARS:
        stem = name[: -len(ext)]
        keep = max(_MAX_FILENAME_CHARS - len(ext), 1)
        name = f"{stem[:keep]}{ext}"
    return name, ext


def _text_excerpt(data: bytes, ext: str, max_chars: int) -> str | None:
    if ext not in _TEXT_EXTENSIONS or max_chars <= 0:
        return None
    decoded = data.decode("utf-8", errors="replace").strip()
    if not decoded:
        return None
    return decoded[:max_chars]


@engagement_router.post(
    "/{engagement_id}/attachments",
    status_code=status.HTTP_201_CREATED,
    responses={201: {"model": Envelope[EngagementAttachmentOut]}},
)
async def upload_engagement_attachment(
    engagement_id: uuid.UUID,
    request: Request,
    file: UploadFile = File(...),
    ctx: EngagementContext = Depends(
        require_engagement_permission(Permission.ENGAGEMENT_CREATE_AND_RUN)
    ),
) -> dict[str, Any]:
    """Upload a context file that a later intervention can bind to the Agent."""
    del engagement_id
    engagement = ctx.engagement
    if engagement.status is EngagementStatus.ARCHIVED:
        raise ConflictError("任务已归档，无法上传附件")

    settings = get_engine(request).settings
    filename, ext = _validate_and_trim_filename(file.filename)
    max_bytes = settings.attachment_max_bytes
    try:
        data = await file.read(max_bytes + 1)
    finally:
        await file.close()
    if not data:
        raise BadRequestError("附件内容为空")
    if len(data) > max_bytes:
        raise BadRequestError(f"附件超过大小限制（最大 {max_bytes} 字节）")
    content_type = (file.content_type or "application/octet-stream").strip()[:120]
    if not content_type:
        content_type = "application/octet-stream"

    sha256 = hashlib.sha256(data).hexdigest()
    attachment_id = uuid7()
    object_key = f"attachments/{engagement.id}/{attachment_id}{ext}"
    store = create_evidence_store(settings)
    await store.put(object_key, data, content_type, sha256)

    row = EngagementAttachment(
        id=attachment_id,
        engagement_id=engagement.id,
        filename=filename,
        content_type=content_type,
        size_bytes=len(data),
        sha256=sha256,
        object_key=object_key,
        text_excerpt=_text_excerpt(data, ext, settings.attachment_text_excerpt_chars),
        created_by_user_id=ctx.user.id,
    )
    ctx.session.add(row)
    await _record_upload(ctx, request, row)
    return envelope(
        EngagementAttachmentOut.model_validate(row).model_dump(mode="json"),
        get_request_id(request),
    )


async def _record_upload(
    ctx: EngagementContext, request: Request, row: EngagementAttachment
) -> None:
    await record_audit(
        ctx.session,
        workspace_id=ctx.engagement.workspace_id,
        actor_user_id=ctx.user.id,
        actor_ip=get_client_ip(request),
        action="engagement.attachment.uploaded",
        resource_type="engagement_attachment",
        resource_id=str(row.id),
        after={
            "attachment_id": str(row.id),
            "filename": row.filename,
            "size_bytes": row.size_bytes,
            "content_type": row.content_type,
            "sha256": row.sha256,
        },
    )
