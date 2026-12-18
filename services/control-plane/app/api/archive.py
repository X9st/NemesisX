"""Engagement archive (.nmx) export and restore endpoints."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Request, Response

from app.api.deps import (
    EngagementContext,
    get_client_ip,
    get_engine,
    require_engagement_permission,
    require_permission,
)
from app.archive import (
    ArchiveError,
    build_engagement_archive,
    restore_engagement_archive,
)
from app.core.envelope import envelope
from app.core.errors import BadRequestError, NotFoundError
from app.core.rbac import Permission
from app.core.request_context import get_request_id
from app.domain.context import WorkspaceContext
from app.domain.models.identity import Workspace
from app.domain.schemas import Envelope, RestoreResult
from app.domain.services.audit_service import record_audit
from app.infra.evidence_store import create_evidence_store

engagement_router = APIRouter(prefix="/engagements", tags=["archive"])
workspace_router = APIRouter(prefix="/workspaces", tags=["archive"])


@engagement_router.post(
    "/{engagement_id}/archive",
    responses={
        200: {
            "content": {"application/zip": {}},
            "description": "Sanitized .nmx archive (manifest.json + data/*.json + blobs/<sha256>)",
        }
    },
)
async def export_engagement_archive(
    engagement_id: uuid.UUID,
    request: Request,
    ctx: EngagementContext = Depends(
        require_engagement_permission(Permission.EVIDENCE_EXPORT_RAW)
    ),
) -> Response:
    del engagement_id
    engine = get_engine(request)
    workspace = await ctx.session.get(Workspace, ctx.engagement.workspace_id)
    if workspace is None:
        raise NotFoundError("Workspace not found")
    store = create_evidence_store(engine.settings)
    bundle = await build_engagement_archive(
        ctx.session,
        engagement=ctx.engagement,
        workspace=workspace,
        evidence_store=store,
    )
    await record_audit(
        ctx.session,
        workspace_id=ctx.engagement.workspace_id,
        actor_user_id=ctx.user.id,
        actor_ip=get_client_ip(request),
        action="engagement.archive.exported",
        resource_type="engagement",
        resource_id=str(ctx.engagement.id),
        after={
            "filename": bundle.filename,
            "sha256": bundle.sha256,
            "counts": bundle.manifest.get("counts", {}),
        },
    )
    return Response(
        content=bundle.content,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{bundle.filename}"',
            "X-Archive-Sha256": bundle.sha256,
            "Cache-Control": "no-store",
        },
    )


@workspace_router.post(
    "/{workspace_id}/archives/restore",
    responses={200: {"model": Envelope[RestoreResult]}},
)
async def restore_archive_endpoint(
    workspace_id: uuid.UUID,
    request: Request,
    ctx: WorkspaceContext = Depends(
        require_permission(Permission.ENGAGEMENT_CREATE_AND_RUN)
    ),
) -> dict[str, Any]:
    del workspace_id
    content = await request.body()
    if not content:
        raise BadRequestError("archive request body is empty")
    max_bytes = get_engine(request).settings.archive_max_bytes
    if len(content) > max_bytes:
        raise BadRequestError(
            f"archive exceeds maximum allowed size of {max_bytes} bytes"
        )
    workspace = await ctx.session.get(Workspace, ctx.workspace_id)
    if workspace is None:
        raise NotFoundError("Workspace not found")
    store = create_evidence_store(get_engine(request).settings)
    try:
        restored = await restore_engagement_archive(
            ctx.session, workspace=workspace, content=content, evidence_store=store
        )
    except ArchiveError as exc:
        raise BadRequestError(f"invalid archive: {exc}") from exc
    await record_audit(
        ctx.session,
        workspace_id=ctx.workspace_id,
        actor_user_id=ctx.user.id,
        actor_ip=get_client_ip(request),
        action="archive.restored",
        resource_type="engagement",
        resource_id=str(restored.engagement_id),
        after={
            "name": restored.name,
            "assets": restored.assets,
            "checkpoints": restored.checkpoints,
            "findings": restored.findings,
            "playbooks": restored.playbooks,
            "blobs": restored.blobs,
        },
    )
    out = RestoreResult(
        engagement_id=restored.engagement_id,
        name=restored.name,
        assets=restored.assets,
        checkpoints=restored.checkpoints,
        findings=restored.findings,
        evidence_capsules=restored.evidence_capsules,
        playbooks=restored.playbooks,
        side_questions=restored.side_questions,
        retests=restored.retests,
        blobs=restored.blobs,
    )
    return envelope(out.model_dump(mode="json"), get_request_id(request))
