"""Declarative tool registry with operation-mode aware visibility."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

PERMISSION_READ_ONLY = "READ_ONLY"
PERMISSION_ACTIVE_VERIFY = "ACTIVE_VERIFY"


@dataclass(frozen=True, slots=True)
class ToolSpec:
    """Declarative description of one tool visible to the agents."""

    name: str
    description: str
    input_schema: dict[str, Any]
    permission: str = PERMISSION_ACTIVE_VERIFY
    timeout_seconds: float = 120.0
    executor: str = "runner"
    handler: Callable[[dict[str, Any]], Awaitable[Any]] | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_prompt_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "input_schema": self.input_schema,
            "permission": self.permission,
        }


class ToolRegistry:
    """In-memory registry; READ_ONLY engagements only see read-only tools."""

    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec, *, replace: bool = False) -> None:
        if spec.name in self._tools and not replace:
            raise ValueError(f"tool {spec.name!r} is already registered")
        if spec.permission not in (PERMISSION_READ_ONLY, PERMISSION_ACTIVE_VERIFY):
            raise ValueError(f"invalid tool permission {spec.permission!r}")
        self._tools[spec.name] = spec

    def get(self, name: str) -> ToolSpec | None:
        return self._tools.get(name)

    def all_tools(self) -> list[ToolSpec]:
        return list(self._tools.values())

    def list_tools(self, operation_mode: str = PERMISSION_READ_ONLY) -> list[ToolSpec]:
        """Return tools visible under operation_mode; write tools are hidden."""
        mode = operation_mode.strip().upper()
        if mode == PERMISSION_ACTIVE_VERIFY:
            return list(self._tools.values())
        return [tool for tool in self._tools.values() if tool.permission == PERMISSION_READ_ONLY]

    def is_visible(self, name: str, operation_mode: str) -> bool:
        return any(tool.name == name for tool in self.list_tools(operation_mode))


def build_default_tool_registry() -> ToolRegistry:
    """Create the built-in control-plane tool catalog."""
    registry = ToolRegistry()
    registry.register(
        ToolSpec(
            name="replay_http",
            description="Send one HTTP request through the SafetyGateway via a runner node",
            input_schema={
                "type": "object",
                "properties": {
                    "method": {"type": "string"},
                    "url": {"type": "string"},
                    "headers": {"type": "object"},
                    "body": {"type": "string"},
                },
                "required": ["method", "url"],
            },
            permission=PERMISSION_ACTIVE_VERIFY,
            executor="runner_replay_http",
        )
    )
    registry.register(
        ToolSpec(
            name="execute_playbook",
            description="Run a deterministic NemesisX YAML playbook with 0 LLM tokens",
            input_schema={
                "type": "object",
                "properties": {
                    "playbook_yaml": {"type": "string"},
                    "variables": {"type": "object"},
                },
                "required": ["playbook_yaml"],
            },
            permission=PERMISSION_ACTIVE_VERIFY,
            executor="runner_playbook",
        )
    )
    registry.register(
        ToolSpec(
            name="execute_tool",
            description="Run a security tool inside an isolated runner sandbox",
            input_schema={
                "type": "object",
                "properties": {
                    "tool_name": {"type": "string"},
                    "arguments_json": {"type": "string"},
                },
                "required": ["tool_name"],
            },
            permission=PERMISSION_ACTIVE_VERIFY,
            executor="runner_tool",
        )
    )
    registry.register(
        ToolSpec(
            name="search_assets",
            description="Search workspace assets with the asset DSL",
            input_schema={
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
            },
            permission=PERMISSION_READ_ONLY,
            executor="internal",
        )
    )
    registry.register(
        ToolSpec(
            name="memory_search",
            description="Search desensitized cross-engagement experience memories",
            input_schema={
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
            },
            permission=PERMISSION_READ_ONLY,
            executor="internal",
        )
    )
    return registry
