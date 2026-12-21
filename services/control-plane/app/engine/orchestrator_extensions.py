"""Per-engagement dynamic extensions: bound skills + MCP & custom sandbox tools."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field, replace
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.domain.models.engagement import Engagement
from app.domain.models.extensions import (
    BuiltinToolOverride,
    CustomTool,
    McpServer,
    Skill,
)
from app.engine.custom_tools import build_custom_tool_spec
from app.engine.mcp_service import (
    register_cached_mcp_tools,
    resolve_secret_token,
)
from app.engine.tools import ToolRegistry

MAX_SKILL_PROMPT_CHARS = 24_000


@dataclass(slots=True)
class EngagementExtensions:
    """Loaded extension snapshot for one orchestrator branch run."""

    registry: ToolRegistry
    skills_text: str = ""
    skills_meta: list[dict[str, Any]] = field(default_factory=list)
    mcp_servers_meta: list[dict[str, Any]] = field(default_factory=list)
    custom_tools_meta: list[dict[str, Any]] = field(default_factory=list)


def _parse_uuid_list(values: list[str] | None) -> list[uuid.UUID]:
    parsed: list[uuid.UUID] = []
    for raw in values or []:
        try:
            candidate = uuid.UUID(str(raw))
        except (ValueError, AttributeError):
            continue
        if candidate not in parsed:
            parsed.append(candidate)
    return parsed


def clone_tool_registry(base: ToolRegistry) -> ToolRegistry:
    registry = ToolRegistry()
    for spec in base.all_tools():
        registry.register(spec, replace=True)
    return registry


def format_skills_prompt(skills: list[Skill]) -> str:
    if not skills:
        return ""
    blocks: list[str] = [
        "## Bound Skills (operator-selected external methodology)",
        "Apply these methodologies where they do not conflict with operation_mode, "
        "scope boundaries or SafetyGateway rules.",
    ]
    used = len(blocks[0]) + len(blocks[1])
    for skill in skills:
        tags = ", ".join(str(tag) for tag in (skill.tags or [])) or "none"
        description = (skill.description or "").strip() or "none"
        body = (skill.content or "").strip()
        remaining = MAX_SKILL_PROMPT_CHARS - used
        if remaining <= 200:
            blocks.append("- (additional skills omitted due to prompt budget)")
            break
        section = (
            f"### Skill: {skill.name}\n"
            f"- tags: {tags}\n"
            f"- description: {description}\n\n"
            f"{body}\n"
        )
        if len(section) > remaining:
            section = section[: remaining - 24].rstrip() + "\n…(truncated)\n"
        blocks.append(section)
        used += len(section)
    return "\n".join(blocks)


async def _load_skills(
    session: AsyncSession, engagement: Engagement
) -> tuple[str, list[dict[str, Any]]]:
    ids = _parse_uuid_list(engagement.skill_ids)
    if not ids:
        return "", []
    rows = (
        (
            await session.execute(
                select(Skill).where(
                    Skill.workspace_id == engagement.workspace_id,
                    Skill.deleted_at.is_(None),
                    Skill.id.in_(ids),
                )
            )
        )
        .scalars()
        .all()
    )
    by_id = {row.id: row for row in rows}
    ordered = [by_id[item] for item in ids if item in by_id]
    meta = [
        {
            "id": str(skill.id),
            "name": skill.name,
            "description": skill.description,
            "tags": list(skill.tags or []),
        }
        for skill in ordered
    ]
    return format_skills_prompt(ordered), meta


async def _load_custom_tools(
    session: AsyncSession,
    engagement: Engagement,
    registry: ToolRegistry,
) -> list[dict[str, Any]]:
    ids = _parse_uuid_list(engagement.custom_tool_ids)
    if not ids:
        return []
    rows = (
        (
            await session.execute(
                select(CustomTool).where(
                    CustomTool.workspace_id == engagement.workspace_id,
                    CustomTool.deleted_at.is_(None),
                    CustomTool.is_enabled.is_(True),
                    CustomTool.id.in_(ids),
                )
            )
        )
        .scalars()
        .all()
    )
    by_id = {row.id: row for row in rows}
    meta: list[dict[str, Any]] = []
    for item in ids:
        tool = by_id.get(item)
        if tool is None:
            continue
        spec = build_custom_tool_spec(
            tool_id=str(tool.id),
            name=tool.name,
            description=tool.description,
            parameters_schema=dict(tool.parameters_schema or {}),
            command_template=tool.command_template,
            requires_active_mode=bool(tool.requires_active_mode),
        )
        if registry.get(spec.name) is not None:
            continue
        registry.register(spec)
        meta.append(
            {
                "id": str(tool.id),
                "name": tool.name,
                "requires_active_mode": bool(tool.requires_active_mode),
                "permission": spec.permission,
            }
        )
    return meta


async def _load_mcp_servers(
    session: AsyncSession,
    engagement: Engagement,
    registry: ToolRegistry,
) -> list[dict[str, Any]]:
    ids = _parse_uuid_list(engagement.mcp_server_ids)
    if not ids:
        return []
    rows = (
        (
            await session.execute(
                select(McpServer).where(
                    McpServer.workspace_id == engagement.workspace_id,
                    McpServer.deleted_at.is_(None),
                    McpServer.is_enabled.is_(True),
                    McpServer.id.in_(ids),
                )
            )
        )
        .scalars()
        .all()
    )
    by_id = {row.id: row for row in rows}
    meta: list[dict[str, Any]] = []
    for item in ids:
        server = by_id.get(item)
        if server is None:
            continue
        token = await resolve_secret_token(session, server.secret_id)
        tools = list(server.cached_tools or [])
        specs = register_cached_mcp_tools(
            registry,
            server_id=str(server.id),
            server_name=server.name,
            transport=server.transport.value,
            endpoint_url=server.endpoint_url,
            token=token,
            tools=tools,
            timeout=float(get_settings().mcp_timeout_seconds),
        )
        meta.append(
            {
                "id": str(server.id),
                "name": server.name,
                "transport": server.transport.value,
                "tool_count": len(specs),
                "tools": [spec.name for spec in specs],
            }
        )
    return meta


async def _apply_builtin_overrides(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    registry: ToolRegistry,
) -> None:
    """Apply workspace overrides: hide disabled non-core tools, append prompts."""
    rows = (
        (
            await session.execute(
                select(BuiltinToolOverride).where(
                    BuiltinToolOverride.workspace_id == workspace_id
                )
            )
        )
        .scalars()
        .all()
    )
    for override in rows:
        spec = registry.get(override.tool_name)
        if spec is None:
            continue
        if not override.is_enabled:
            registry.remove(override.tool_name)
            continue
        prompt = (override.custom_prompt or "").strip()
        if prompt:
            registry.register(
                replace(spec, description=f"{spec.description}\n调用提示：{prompt}"),
                replace=True,
            )


async def load_engagement_extensions(
    session: AsyncSession,
    engagement: Engagement,
    base_tools: ToolRegistry,
) -> EngagementExtensions:
    """Clone base tools and register bound skills / MCP / custom tools."""
    registry = clone_tool_registry(base_tools)
    await _apply_builtin_overrides(session, engagement.workspace_id, registry)
    skills_text, skills_meta = await _load_skills(session, engagement)
    custom_meta = await _load_custom_tools(session, engagement, registry)
    mcp_meta = await _load_mcp_servers(session, engagement, registry)
    return EngagementExtensions(
        registry=registry,
        skills_text=skills_text,
        skills_meta=skills_meta,
        mcp_servers_meta=mcp_meta,
        custom_tools_meta=custom_meta,
    )
