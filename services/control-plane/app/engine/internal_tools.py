"""Executable handlers for built-in control-plane ("internal") tools."""

from __future__ import annotations

import uuid
from dataclasses import replace
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.dsl import compile_asset_query
from app.domain.dsl.errors import DslError
from app.domain.models.asset import Asset
from app.engine.memory import Embedder, HashEmbedder, MemoryService
from app.engine.tools import ToolRegistry

_DEFAULT_LIMIT = 20
_MAX_LIMIT = 100


def _clamp_limit(value: object, default: int = _DEFAULT_LIMIT) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return default
    try:
        parsed = int(value)
    except ValueError:
        return default
    return max(1, min(_MAX_LIMIT, parsed))


def _asset_summary(asset: Asset) -> dict[str, Any]:
    return {
        "id": str(asset.id),
        "asset_type": asset.asset_type.value,
        "identifier": asset.identifier,
        "normalized_host": asset.normalized_host,
        "port": asset.port,
        "tech_stack": list(asset.tech_stack or []),
        "tags": list(asset.tags or []),
        "source": asset.source.value,
        "risk_score": float(asset.risk_score or 0.0),
        "last_seen_at": asset.last_seen_at.isoformat() if asset.last_seen_at else None,
    }


async def search_assets_handler(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    arguments: dict[str, Any],
) -> dict[str, Any]:
    """Execute the workspace-scoped asset DSL query for ``search_assets``."""
    query = str(arguments.get("query") or "").strip()
    if not query:
        raise ValueError("search_assets 需要 query 参数（资产检索 DSL，如 type = 'WEB_APP'）")
    try:
        compiled = compile_asset_query(query, workspace_id=workspace_id)
    except DslError as exc:
        raise ValueError(f"资产检索 DSL 无效：{exc}") from exc
    limit = _clamp_limit(arguments.get("limit"))
    from app.infra.repositories import AssetRepository

    repo = AssetRepository(session, workspace_id)
    rows = list(
        (
            await session.execute(
                repo.base_select()
                .where(compiled.where)
                .order_by(Asset.id.desc())
                .limit(limit)
            )
        )
        .scalars()
        .all()
    )
    total = int(
        (
            await session.execute(
                repo.scope(select(func.count()).select_from(Asset)).where(compiled.where)
            )
        ).scalar_one()
    )
    return {
        "query": query,
        "total": total,
        "items": [_asset_summary(row) for row in rows],
    }


async def memory_search_handler(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    arguments: dict[str, Any],
    *,
    embedder: Embedder | None = None,
) -> dict[str, Any]:
    """Execute desensitized experience retrieval for ``memory_search``."""
    query = str(arguments.get("query") or "").strip()
    if not query:
        raise ValueError("memory_search 需要 query 参数（用于检索历史漏洞经验）")
    top_k = min(_clamp_limit(arguments.get("top_k"), default=5), 20)
    service = MemoryService(session, embedder or HashEmbedder())
    memories = await service.retrieve(
        workspace_id=workspace_id,
        query=query,
        top_k=top_k,
        threshold=0.78,
    )
    items = [
        {
            "vuln_class": item.memory.vuln_class,
            "similarity": item.similarity,
            "tech_fingerprints": list(item.memory.tech_fingerprints or []),
            "obstacle_summary": item.memory.obstacle_summary,
            "bypass_strategy_md": item.memory.bypass_strategy_md,
        }
        for item in memories
    ]
    return {"query": query, "count": len(items), "items": items}


def bind_internal_tool_handlers(
    registry: ToolRegistry,
    *,
    session: AsyncSession,
    workspace_id: uuid.UUID,
    embedder: Embedder | None = None,
) -> None:
    """Attach real executable handlers to ``executor="internal"`` tools."""
    resolved_embedder = embedder or HashEmbedder()

    async def _search_assets(arguments: dict[str, Any]) -> Any:
        return await search_assets_handler(session, workspace_id, arguments)

    async def _memory_search(arguments: dict[str, Any]) -> Any:
        return await memory_search_handler(
            session, workspace_id, arguments, embedder=resolved_embedder
        )

    for name, handler in (
        ("search_assets", _search_assets),
        ("memory_search", _memory_search),
    ):
        spec = registry.get(name)
        if spec is None:
            continue
        registry.register(replace(spec, handler=handler), replace=True)
