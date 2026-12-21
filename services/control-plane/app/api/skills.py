"""Skill library endpoints: workspace-scoped CRUD and external import."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, File, Request, UploadFile, status
from sqlalchemy import case, select, text

from app.api.deps import get_client_ip, require_permission
from app.core.config import get_settings
from app.core.envelope import envelope
from app.core.errors import BadRequestError, NotFoundError
from app.core.rbac import Permission
from app.core.request_context import get_request_id
from app.domain.context import WorkspaceContext
from app.domain.enums import SkillSourceType
from app.domain.models.extensions import Skill
from app.domain.schemas import Envelope, SkillCreate, SkillOut, SkillUpdate
from app.domain.services.audit_service import record_audit
from app.domain.services.builtin_skills import ensure_builtin_skills
from app.domain.services.skill_import import (
    parse_skill_markdown,
    parse_skill_zip,
)

router = APIRouter(prefix="/workspaces/{workspace_id}/skills", tags=["skills"])

_READ = Depends(require_permission(Permission.WORKSPACE_READ))
_WRITE = Depends(require_permission(Permission.EXTENSION_MANAGE))


def _clean_tags(tags: list[str]) -> list[str]:
    cleaned: list[str] = []
    for raw in tags:
        tag = str(raw).strip().lstrip("#").strip()
        if not tag:
            continue
        tag = tag[:40]
        if tag not in cleaned:
            cleaned.append(tag)
        if len(cleaned) >= 20:
            break
    return cleaned


async def _get_skill(ctx: WorkspaceContext, skill_id: uuid.UUID) -> Skill:
    skill = await ctx.session.scalar(
        select(Skill).where(
            Skill.id == skill_id,
            Skill.workspace_id == ctx.workspace_id,
            Skill.deleted_at.is_(None),
        )
    )
    if skill is None:
        raise NotFoundError("Skill not found")
    return skill


async def _skill_stats(ctx: WorkspaceContext) -> dict[str, tuple[int, datetime | None]]:
    """Aggregate distinct task loads per skill from checkpoint skill metadata."""
    rows = (
        await ctx.session.execute(
            text(
                """
                SELECT elem->>'id' AS skill_id,
                       COUNT(DISTINCT cn.engagement_id) AS call_count,
                       MAX(cn.created_at) AS last_used_at
                FROM checkpoint_nodes cn
                JOIN engagements e ON e.id = cn.engagement_id
                CROSS JOIN LATERAL jsonb_array_elements(
                    CASE WHEN jsonb_typeof(cn.payload->'skills') = 'array'
                         THEN cn.payload->'skills' ELSE '[]'::jsonb END
                ) AS elem
                WHERE e.workspace_id = :workspace_id
                  AND cn.payload ? 'skills'
                  AND elem ? 'id'
                GROUP BY elem->>'id'
                """
            ),
            {"workspace_id": ctx.workspace_id},
        )
    ).all()
    stats: dict[str, tuple[int, datetime | None]] = {}
    for row in rows:
        skill_id = row[0]
        if not skill_id:
            continue
        last_used = row[2]
        stats[str(skill_id)] = (
            int(row[1]),
            last_used if isinstance(last_used, datetime) else None,
        )
    return stats


def _serialize_skill(
    skill: Skill, stats: dict[str, tuple[int, datetime | None]] | None = None
) -> dict[str, Any]:
    call_count, last_used_at = (stats or {}).get(str(skill.id), (0, None))
    return SkillOut(
        id=skill.id,
        workspace_id=skill.workspace_id,
        name=skill.name,
        description=skill.description,
        content=skill.content,
        tags=list(skill.tags or []),
        source_type=skill.source_type,
        is_enabled=skill.is_enabled,
        call_count=call_count,
        last_used_at=last_used_at,
        created_at=skill.created_at,
        updated_at=skill.updated_at,
    ).model_dump(mode="json")


def _skill_audit(skill: Skill) -> dict[str, Any]:
    return {
        "name": skill.name,
        "description": skill.description,
        "tags": list(skill.tags or []),
        "source_type": skill.source_type.value,
        "is_enabled": skill.is_enabled,
        "content_length": len(skill.content or ""),
    }


@router.get("", responses={200: {"model": Envelope[list[SkillOut]]}})
async def list_skills(
    request: Request,
    workspace_id: uuid.UUID,
    ctx: WorkspaceContext = _READ,
) -> dict[str, Any]:
    del workspace_id
    await ensure_builtin_skills(ctx.session, ctx.workspace_id)
    rows = (
        (
            await ctx.session.execute(
                select(Skill)
                .where(
                    Skill.workspace_id == ctx.workspace_id,
                    Skill.deleted_at.is_(None),
                )
                .order_by(
                    case(
                        (Skill.source_type == SkillSourceType.BUILTIN, 0),
                        else_=1,
                    ),
                    Skill.created_at.desc(),
                    Skill.id.desc(),
                )
            )
        )
        .scalars()
        .all()
    )
    stats = await _skill_stats(ctx)
    items = [_serialize_skill(row, stats) for row in rows]
    return envelope(items, get_request_id(request))


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    responses={201: {"model": Envelope[SkillOut]}},
)
async def create_skill(
    payload: SkillCreate,
    request: Request,
    ctx: WorkspaceContext = _WRITE,
) -> dict[str, Any]:
    skill = Skill(
        workspace_id=ctx.workspace_id,
        name=payload.name.strip(),
        description=payload.description.strip(),
        content=payload.content,
        tags=_clean_tags(payload.tags),
        source_type=SkillSourceType.MANUAL,
        is_enabled=payload.is_enabled,
    )
    ctx.session.add(skill)
    await ctx.session.flush()
    await record_audit(
        ctx.session,
        workspace_id=ctx.workspace_id,
        actor_user_id=ctx.user.id,
        actor_ip=get_client_ip(request),
        action="skill.created",
        resource_type="skill",
        resource_id=str(skill.id),
        after=_skill_audit(skill),
    )
    return envelope(_serialize_skill(skill), get_request_id(request))


@router.post(
    "/import",
    status_code=status.HTTP_201_CREATED,
    responses={201: {"model": Envelope[SkillOut]}},
)
async def import_skill(
    request: Request,
    file: UploadFile = File(...),
    ctx: WorkspaceContext = _WRITE,
) -> dict[str, Any]:
    filename = (file.filename or "").strip()
    lowered = filename.lower()
    settings = get_settings()
    if lowered.endswith((".md", ".markdown")):
        raw = await file.read(settings.skill_import_max_bytes + 1)
        if len(raw) > settings.skill_import_max_bytes:
            raise BadRequestError("技能文件超过大小限制")
        parsed = parse_skill_markdown(raw, filename=filename)
        source_type = SkillSourceType.IMPORT_MD
    elif lowered.endswith(".zip"):
        raw = await file.read(settings.skill_import_max_bytes + 1)
        if len(raw) > settings.skill_import_max_bytes:
            raise BadRequestError("技能包超过大小限制")
        parsed = parse_skill_zip(raw, filename=filename)
        source_type = SkillSourceType.IMPORT_ZIP
    else:
        raise BadRequestError("仅支持导入 .md 或 .zip 格式的技能")
    await file.close()
    skill = Skill(
        workspace_id=ctx.workspace_id,
        name=parsed.name,
        description=parsed.description,
        content=parsed.content,
        tags=_clean_tags(list(parsed.tags)),
        source_type=source_type,
        is_enabled=True,
    )
    ctx.session.add(skill)
    await ctx.session.flush()
    await record_audit(
        ctx.session,
        workspace_id=ctx.workspace_id,
        actor_user_id=ctx.user.id,
        actor_ip=get_client_ip(request),
        action="skill.imported",
        resource_type="skill",
        resource_id=str(skill.id),
        after={**_skill_audit(skill), "filename": filename[:255]},
    )
    return envelope(_serialize_skill(skill), get_request_id(request))


@router.get("/{skill_id}", responses={200: {"model": Envelope[SkillOut]}})
async def get_skill(
    skill_id: uuid.UUID,
    request: Request,
    ctx: WorkspaceContext = _READ,
) -> dict[str, Any]:
    skill = await _get_skill(ctx, skill_id)
    stats = await _skill_stats(ctx)
    return envelope(_serialize_skill(skill, stats), get_request_id(request))


@router.patch("/{skill_id}", responses={200: {"model": Envelope[SkillOut]}})
async def update_skill(
    skill_id: uuid.UUID,
    payload: SkillUpdate,
    request: Request,
    ctx: WorkspaceContext = _WRITE,
) -> dict[str, Any]:
    skill = await _get_skill(ctx, skill_id)
    before = _skill_audit(skill)
    changes = payload.model_dump(exclude_unset=True)
    if skill.source_type is SkillSourceType.BUILTIN:
        locked = [
            field
            for field in ("name", "description", "content", "tags")
            if field in changes and changes[field] is not None
        ]
        if locked:
            raise BadRequestError("内置技能不可直接修改，请复制为自定义技能后编辑")
    if "name" in changes and changes["name"] is not None:
        skill.name = str(changes["name"]).strip()
    if "description" in changes and changes["description"] is not None:
        skill.description = str(changes["description"]).strip()
    if "content" in changes and changes["content"] is not None:
        skill.content = str(changes["content"])
    if "tags" in changes and changes["tags"] is not None:
        skill.tags = _clean_tags(list(changes["tags"]))
    if "is_enabled" in changes and changes["is_enabled"] is not None:
        skill.is_enabled = bool(changes["is_enabled"])
    await ctx.session.flush()
    await ctx.session.refresh(skill)
    await record_audit(
        ctx.session,
        workspace_id=ctx.workspace_id,
        actor_user_id=ctx.user.id,
        actor_ip=get_client_ip(request),
        action="skill.updated",
        resource_type="skill",
        resource_id=str(skill.id),
        before=before,
        after=_skill_audit(skill),
    )
    stats = await _skill_stats(ctx)
    return envelope(_serialize_skill(skill, stats), get_request_id(request))


@router.delete("/{skill_id}")
async def delete_skill(
    skill_id: uuid.UUID,
    request: Request,
    ctx: WorkspaceContext = _WRITE,
) -> dict[str, Any]:
    skill = await _get_skill(ctx, skill_id)
    if skill.source_type is SkillSourceType.BUILTIN:
        raise BadRequestError("内置技能不可删除，可停用或复制为自定义技能")
    skill.deleted_at = datetime.now(UTC)
    await ctx.session.flush()
    await record_audit(
        ctx.session,
        workspace_id=ctx.workspace_id,
        actor_user_id=ctx.user.id,
        actor_ip=get_client_ip(request),
        action="skill.deleted",
        resource_type="skill",
        resource_id=str(skill.id),
        after={"name": skill.name},
    )
    return envelope({"id": str(skill.id), "deleted": True}, get_request_id(request))
