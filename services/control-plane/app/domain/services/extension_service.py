"""Engagement extension binding resolution (skills, MCP servers, custom tools)."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import BadRequestError
from app.domain.models.extensions import CustomTool, McpServer, Skill
from app.domain.services.builtin_skills import ensure_builtin_skills


async def _resolve_ids(
    session: AsyncSession,
    model: type[Skill] | type[McpServer] | type[CustomTool],
    *,
    workspace_id: uuid.UUID,
    requested: list[uuid.UUID] | None,
    label: str,
) -> list[str]:
    if requested is None:
        rows = (
            (
                await session.execute(
                    select(model.id)
                    .where(
                        model.workspace_id == workspace_id,
                        model.deleted_at.is_(None),
                        model.is_enabled.is_(True),
                    )
                    .order_by(model.created_at.asc(), model.id.asc())
                )
            )
            .scalars()
            .all()
        )
        return [str(item) for item in rows]
    unique: list[str] = []
    for raw_id in requested:
        text = str(raw_id)
        if text not in unique:
            unique.append(text)
    if not unique:
        return []
    parsed_ids = [uuid.UUID(item) for item in unique]
    found = set(
        (
            await session.execute(
                select(model.id).where(
                    model.workspace_id == workspace_id,
                    model.deleted_at.is_(None),
                    model.id.in_(parsed_ids),
                )
            )
        )
        .scalars()
        .all()
    )
    missing = [item for item in unique if uuid.UUID(item) not in found]
    if missing:
        raise BadRequestError(f"{label} contains unknown or deleted ids: {', '.join(missing[:5])}")
    return unique


async def resolve_extension_bindings(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    *,
    skill_ids: list[uuid.UUID] | None,
    mcp_server_ids: list[uuid.UUID] | None,
    custom_tool_ids: list[uuid.UUID] | None,
) -> tuple[list[str], list[str], list[str]]:
    """Resolve explicit ids or inherit workspace-enabled defaults (None)."""
    await ensure_builtin_skills(session, workspace_id)
    resolved_skills = await _resolve_ids(
        session, Skill, workspace_id=workspace_id, requested=skill_ids, label="skill_ids"
    )
    resolved_mcp = await _resolve_ids(
        session,
        McpServer,
        workspace_id=workspace_id,
        requested=mcp_server_ids,
        label="mcp_server_ids",
    )
    resolved_tools = await _resolve_ids(
        session,
        CustomTool,
        workspace_id=workspace_id,
        requested=custom_tool_ids,
        label="custom_tool_ids",
    )
    return resolved_skills, resolved_mcp, resolved_tools
