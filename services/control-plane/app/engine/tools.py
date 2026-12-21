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

    def remove(self, name: str) -> None:
        """Remove a tool from this registry (used for per-workspace overrides)."""
        self._tools.pop(name, None)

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
            metadata={
                "display_name": "HTTP 流量重放",
                "description_zh": (
                    "通过扫描节点的安全护栏网关重放单次 HTTP 请求，自动执行作用域与操作模式校验，"
                    "并记录请求证据摘要。"
                ),
                "category": "漏洞验证",
                "bound_roles": ["执行引擎"],
                "is_core": True,
            },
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
            metadata={
                "display_name": "0-Token 复测脚本执行",
                "description_zh": (
                    "在扫描节点上确定性回放 NemesisX YAML 复测脚本，不消耗模型 Token，"
                    "输出 STILL_VULNERABLE / FIXED / INCONCLUSIVE 三态结论。"
                ),
                "category": "漏洞验证",
                "bound_roles": ["复测引擎"],
                "is_core": True,
            },
        )
    )
    registry.register(
        ToolSpec(
            name="execute_tool",
            description=(
                "Run a security tool inside an isolated runner sandbox. "
                "arguments_json must be a JSON string array, e.g. "
                '["-sS", "https://example.com"] or {"args": [...]}; '
                'never pass {"command": "..."} shell strings.'
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "tool_name": {
                        "type": "string",
                        "description": "Security tool binary name, e.g. curl / ffuf / sqlmap.",
                    },
                    "arguments_json": {
                        "type": "string",
                        "description": (
                            'JSON string array of argv items, e.g. '
                            '["-sS", "https://target.example/"] or {"args": [...]}; '
                            "no shell command strings, pipes or redirection."
                        ),
                        "examples": [
                            '["-sS", "https://target.example/"]',
                            '{"args": ["-sS", "https://target.example/"]}',
                        ],
                    },
                },
                "required": ["tool_name", "arguments_json"],
            },
            permission=PERMISSION_ACTIVE_VERIFY,
            executor="runner_tool",
            metadata={
                "display_name": "沙箱安全工具执行",
                "description_zh": (
                    "在隔离沙箱内运行指定的安全工具或自定义工具，所有出站流量强制经过安全护栏"
                    "网关代理，并受资源配额与超时限制。"
                ),
                "category": "漏洞验证",
                "bound_roles": ["执行引擎"],
                "is_core": True,
            },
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
            metadata={
                "display_name": "资产库检索",
                "description_zh": (
                    "使用资产检索 DSL 在当前工作空间内按类型、主机、端口、标签与风险值等"
                    "条件检索资产清单。"
                ),
                "category": "资产与漏洞管理",
                "bound_roles": ["规划引擎", "执行引擎"],
                "is_core": False,
            },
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
            metadata={
                "display_name": "经验记忆检索",
                "description_zh": (
                    "从跨任务经验库中语义检索脱敏后的历史测试策略与漏洞经验，"
                    "为规划与执行提供参考。"
                ),
                "category": "编排协作",
                "bound_roles": ["规划引擎", "执行引擎"],
                "is_core": False,
            },
        )
    )
    return registry
