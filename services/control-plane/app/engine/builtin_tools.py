"""Built-in tool catalog derived from the declarative ToolRegistry."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.engine.tools import PERMISSION_ACTIVE_VERIFY, ToolRegistry, ToolSpec


@dataclass(frozen=True, slots=True)
class BuiltinToolInfo:
    """Public description of one built-in tool exposed to the API/UI."""

    name: str
    display_name: str
    description: str
    category: str
    bound_roles: tuple[str, ...]
    requires_active_mode: bool
    parameters_schema: dict[str, Any]
    is_core: bool
    spec: ToolSpec


def _bound_roles(raw: object) -> tuple[str, ...]:
    if isinstance(raw, (list, tuple)):
        roles = [str(item).strip() for item in raw if str(item).strip()]
        if roles:
            return tuple(roles)
    return ("执行引擎",)


def catalog_builtin_tools(registry: ToolRegistry) -> list[BuiltinToolInfo]:
    """Build the built-in tool catalog dynamically from the live registry."""
    items: list[BuiltinToolInfo] = []
    for spec in registry.all_tools():
        meta = spec.metadata if isinstance(spec.metadata, dict) else {}
        items.append(
            BuiltinToolInfo(
                name=spec.name,
                display_name=str(meta.get("display_name") or spec.name),
                description=str(meta.get("description_zh") or spec.description),
                category=str(meta.get("category") or "编排协作"),
                bound_roles=_bound_roles(meta.get("bound_roles")),
                requires_active_mode=spec.permission == PERMISSION_ACTIVE_VERIFY,
                parameters_schema=dict(spec.input_schema or {"type": "object"}),
                is_core=bool(meta.get("is_core", False)),
                spec=spec,
            )
        )
    return items
