"""Built-in preset security methodology skills seeded per workspace.

The long-form SOP bodies live as Markdown files under ``builtin_skill_docs/`` so
they can be edited/reviewed like documentation while still shipping inside the
application image.  ``ensure_builtin_skills`` is idempotent and also upgrades
existing built-in rows in place after a release, without touching user-created
skills or resetting the enabled/disabled toggle.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.domain.enums import SkillSourceType
from app.domain.models.extensions import Skill
from app.domain.models.identity import Workspace

_DOCS_DIR = Path(__file__).resolve().parent / "builtin_skill_docs"


@dataclass(frozen=True, slots=True)
class BuiltinSkillDef:
    """One out-of-the-box skill definition shipped with the control plane."""

    key: str
    name: str
    description: str
    tags: tuple[str, ...]
    content: str


@cache
def load_builtin_skill_doc(key: str) -> str:
    """Read one built-in SOP Markdown document bundled with the package."""
    path = _DOCS_DIR / f"{key}.md"
    content = path.read_text(encoding="utf-8").strip()
    if not content:
        raise RuntimeError(f"builtin skill document is empty: {path}")
    return f"{content}\n"


BUILTIN_SKILLS: tuple[BuiltinSkillDef, ...] = (
    BuiltinSkillDef(
        key="web-recon-baseline",
        name="Web 攻击面测绘与信息收集",
        description=(
            "第一波起手探测与攻击面测绘实战 SOP：基线指纹、公开 JS 接口与敏感端点提取、"
            "线索分级分流、深度组合验证与止损收敛，工具适配 replay_http / execute_tool argv。"
        ),
        tags=("web-recon-baseline", "信息收集", "攻击面测绘", "JS提取", "只读模式"),
        content=load_builtin_skill_doc("web-recon-baseline"),
    ),
    BuiltinSkillDef(
        key="api-authz-audit",
        name="API 认证与越权专项排查",
        description=(
            "REST / GraphQL 接口认证与越权实战审计 SOP：角色基线矩阵、未授权访问、"
            "IDOR/BOLA、BFLA、JWT 与认证绕过验证、危害闭环证明与低价值去噪。"
        ),
        tags=("api-authz-audit", "越权", "API 认证", "IDOR", "JWT"),
        content=load_builtin_skill_doc("api-authz-audit"),
    ),
    BuiltinSkillDef(
        key="vuln-verify-workflow",
        name="常见高危漏洞严谨验证",
        description=(
            "SQL 注入、RCE、文件读写/上传、SSRF、SSTI、XXE、反序列化等高危漏洞的"
            "最小无害化实战验证 SOP：基线探针、信号分流、铁证标准与误报排除。"
        ),
        tags=("vuln-verify-workflow", "漏洞验证", "证据链", "SQL注入", "SSRF"),
        content=load_builtin_skill_doc("vuln-verify-workflow"),
    ),
    BuiltinSkillDef(
        key="sast-triage-guide",
        name="源码风险线索复核",
        description=(
            "SAST 线索实战分诊 SOP：路由与鉴权上下文核对、Source→Sink 污点复核、"
            "防护与可达性排除、运行态最小无害复现与误报收敛。"
        ),
        tags=("sast-triage-guide", "SAST", "源码复核", "污点分析"),
        content=load_builtin_skill_doc("sast-triage-guide"),
    ),
)

BUILTIN_SKILL_NAMES: tuple[str, ...] = tuple(item.name for item in BUILTIN_SKILLS)
BUILTIN_SKILLS_BY_KEY: dict[str, BuiltinSkillDef] = {item.key: item for item in BUILTIN_SKILLS}


def _match_definition(row: Skill) -> BuiltinSkillDef | None:
    """Resolve which built-in definition an existing row corresponds to."""
    for definition in BUILTIN_SKILLS:
        if row.name == definition.name:
            return definition
    tags = set(row.tags or [])
    for definition in BUILTIN_SKILLS:
        if definition.key in tags:
            return definition
    return None


def _apply_definition(row: Skill, definition: BuiltinSkillDef) -> bool:
    """Synchronize a built-in row with the shipped template; keep ``is_enabled``."""
    desired_tags = list(definition.tags)
    if (
        row.description == definition.description
        and row.content == definition.content
        and list(row.tags or []) == desired_tags
    ):
        return False
    row.description = definition.description
    row.content = definition.content
    row.tags = desired_tags
    return True


async def ensure_builtin_skills(session: AsyncSession, workspace_id: uuid.UUID) -> list[Skill]:
    """Ensure built-in skill rows exist and are up to date for ``workspace_id``.

    * Missing built-in skills are created (enabled by default).
    * Existing ``BUILTIN`` rows are upgraded to the latest description/content/tags
      while preserving their ``id`` and ``is_enabled`` toggle.
    * User-created or imported skills (e.g. a custom ``src-hunt``) are never read
      or modified.
    """
    rows = list(
        (
            await session.execute(
                select(Skill).where(
                    Skill.workspace_id == workspace_id,
                    Skill.source_type == SkillSourceType.BUILTIN,
                    Skill.deleted_at.is_(None),
                )
            )
        )
        .scalars()
        .all()
    )
    by_key: dict[str, Skill] = {}
    for row in rows:
        definition = _match_definition(row)
        if definition is not None and definition.key not in by_key:
            by_key[definition.key] = row

    changed = False
    result: list[Skill] = []
    for definition in BUILTIN_SKILLS:
        existing = by_key.get(definition.key)
        if existing is not None:
            if _apply_definition(existing, definition):
                changed = True
            result.append(existing)
            continue
        row = Skill(
            workspace_id=workspace_id,
            name=definition.name,
            description=definition.description,
            content=definition.content,
            tags=list(definition.tags),
            source_type=SkillSourceType.BUILTIN,
            is_enabled=True,
        )
        session.add(row)
        result.append(row)
        changed = True
    if changed:
        await session.flush()
    return result


async def sync_builtin_skills_for_all_workspaces(
    session_factory: async_sessionmaker[AsyncSession],
) -> int:
    """Upgrade built-in skills for every active workspace (called on startup).

    Returns the number of workspaces processed.  Custom/imported skills are left
    untouched because only ``BUILTIN`` rows are considered.
    """
    async with session_factory() as session:
        workspace_ids = list(
            (
                await session.execute(
                    select(Workspace.id).where(Workspace.deleted_at.is_(None))
                )
            )
            .scalars()
            .all()
        )
        for workspace_id in workspace_ids:
            await ensure_builtin_skills(session, workspace_id)
        await session.commit()
    # Startup sync is a one-shot task running in the server lifespan loop; drop
    # its pooled connection so later request loops never inherit a connection
    # bound to the startup event loop.
    bind = session_factory.kw.get("bind")
    if isinstance(bind, AsyncEngine):
        await bind.dispose()
    return len(workspace_ids)
