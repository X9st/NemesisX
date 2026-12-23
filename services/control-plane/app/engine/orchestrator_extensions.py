"""Per-engagement dynamic extensions: bound skills + MCP & custom sandbox tools."""

from __future__ import annotations

import re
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
from app.engine.internal_tools import bind_internal_tool_handlers
from app.engine.mcp_service import (
    register_cached_mcp_tools,
    resolve_secret_token,
)
from app.engine.memory import Embedder
from app.engine.tools import ToolRegistry

MAX_SKILL_PROMPT_CHARS = 16_000
MAX_ACTIVE_SKILLS = 2
SKILL_INDEX_DESC_CHARS = 160
_CJK_WORD_RE = re.compile(r"[\u4e00-\u9fff]{2}")
_SPLIT_RE = re.compile(r"[\s,，。；;、/|:：()（）\-_]+")


@dataclass(frozen=True, slots=True)
class SkillPromptEntry:
    """Serializable snapshot of one bound skill used for per-step selection."""

    name: str
    description: str
    tags: tuple[str, ...]
    content: str


@dataclass(slots=True)
class EngagementExtensions:
    """Loaded extension snapshot for one orchestrator branch run."""

    registry: ToolRegistry
    skills: list[SkillPromptEntry] = field(default_factory=list)
    skills_text: str = ""
    skills_meta: list[dict[str, Any]] = field(default_factory=list)
    mcp_servers_meta: list[dict[str, Any]] = field(default_factory=list)
    custom_tools_meta: list[dict[str, Any]] = field(default_factory=list)

    def skills_prompt_for(self, query: str, *, operation_mode: str = "") -> str:
        """Render a compact skill index plus only skills matched to this step."""
        return format_skills_prompt(self.skills, query=query, operation_mode=operation_mode)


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


def _score_skill(entry: SkillPromptEntry, haystack: str) -> int:
    score = 0
    name = entry.name.strip().lower()
    if not name:
        return 0
    if name in haystack:
        score += 10
    for part in _SPLIT_RE.split(name):
        if len(part) >= 2 and part in haystack:
            score += 4
    for tag in entry.tags:
        cleaned = str(tag).strip().lower()
        if not cleaned:
            continue
        if cleaned in haystack:
            score += 6
        for part in _SPLIT_RE.split(cleaned):
            if len(part) >= 2 and part in haystack:
                score += 2
    description = entry.description.strip().lower()
    for part in _SPLIT_RE.split(description):
        if 2 <= len(part) <= 12 and part in haystack:
            score += 2
    for text in (name, *(str(tag).lower() for tag in entry.tags)):
        for index in range(len(text) - 1):
            pair = text[index : index + 2]
            if _CJK_WORD_RE.fullmatch(pair) and pair in haystack:
                score += 1
    return score


def format_skills_prompt(
    skills: list[SkillPromptEntry],
    *,
    query: str = "",
    operation_mode: str = "",
) -> str:
    """Inject a short index for all skills plus full text only for matched skills."""
    if not skills:
        return ""
    haystack = f"{query} {operation_mode}".lower()
    if len(skills) == 1:
        selected = list(skills)
    else:
        scored = [
            (_score_skill(skill, haystack), index, skill)
            for index, skill in enumerate(skills)
        ]
        scored.sort(key=lambda item: (-item[0], item[1]))
        selected = [skill for score, _index, skill in scored if score > 0][:MAX_ACTIVE_SKILLS]
    lines: list[str] = [
        "## Bound Skills (operator-selected external methodology)",
        "Apply these methodologies where they do not conflict with operation_mode, "
        "scope boundaries or SafetyGateway rules.",
        "### Skill index (only skills matched to the current step include full guidance)",
    ]
    for entry in skills:
        tags = ", ".join(str(tag) for tag in entry.tags) or "none"
        desc = (entry.description or "no description").strip()[:SKILL_INDEX_DESC_CHARS]
        lines.append(f"- {entry.name} [{tags}]: {desc}")
    used = sum(len(line) + 1 for line in lines)
    if selected:
        lines.append("")
        lines.append("### Active skill guidance (matched to the current step)")
        for entry in selected:
            remaining = MAX_SKILL_PROMPT_CHARS - used
            if remaining <= 200:
                lines.append("- (additional matched skills omitted due to prompt budget)")
                break
            tags = ", ".join(str(tag) for tag in entry.tags) or "none"
            desc = (entry.description or "").strip() or "none"
            section = (
                f"### Skill: {entry.name}\n"
                f"- tags: {tags}\n"
                f"- description: {desc}\n\n"
                f"{entry.content.strip()}\n"
            )
            if len(section) > remaining:
                section = section[: remaining - 24].rstrip() + "\n…(truncated)\n"
            lines.append(section)
            used += len(section) + 1
    return "\n".join(lines)


async def _load_skills(
    session: AsyncSession, engagement: Engagement
) -> tuple[list[SkillPromptEntry], list[dict[str, Any]]]:
    ids = _parse_uuid_list(engagement.skill_ids)
    if not ids:
        return [], []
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
    entries = [
        SkillPromptEntry(
            name=skill.name,
            description=skill.description or "",
            tags=tuple(str(tag) for tag in (skill.tags or [])),
            content=skill.content or "",
        )
        for skill in ordered
    ]
    return entries, meta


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
    *,
    embedder: Embedder | None = None,
) -> EngagementExtensions:
    """Clone base tools and register bound skills / MCP / custom tools."""
    registry = clone_tool_registry(base_tools)
    await _apply_builtin_overrides(session, engagement.workspace_id, registry)
    bind_internal_tool_handlers(
        registry,
        session=session,
        workspace_id=engagement.workspace_id,
        embedder=embedder,
    )
    skills, skills_meta = await _load_skills(session, engagement)
    custom_meta = await _load_custom_tools(session, engagement, registry)
    mcp_meta = await _load_mcp_servers(session, engagement, registry)
    return EngagementExtensions(
        registry=registry,
        skills=skills,
        skills_text=format_skills_prompt(skills, query="", operation_mode=""),
        skills_meta=skills_meta,
        mcp_servers_meta=mcp_meta,
        custom_tools_meta=custom_meta,
    )
