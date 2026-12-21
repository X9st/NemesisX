"""Custom sandbox tools: template validation, safe argv rendering, ToolSpec builder."""

from __future__ import annotations

import json
import re
import shlex
from typing import Any

from app.core.errors import BadRequestError
from app.engine.tools import (
    PERMISSION_ACTIVE_VERIFY,
    PERMISSION_READ_ONLY,
    ToolSpec,
    build_default_tool_registry,
)

PLACEHOLDER_RE = re.compile(r"\{\{\s*([A-Za-z_][A-Za-z0-9_-]*)\s*\}\}")
_RESERVED_TOOL_NAMES = frozenset(tool.name for tool in build_default_tool_registry().all_tools())
_FORBIDDEN_SHELL_CHARS = set(";|&`$<>()\n\r\x00")
_SHELL_BINARIES = frozenset(
    {
        "sh",
        "bash",
        "zsh",
        "dash",
        "ksh",
        "csh",
        "tcsh",
        "fish",
        "cmd",
        "cmd.exe",
        "powershell",
        "powershell.exe",
        "pwsh",
    }
)
_SENTINEL = "\x1f{}\x1f"
_SENTINEL_RE = re.compile("\x1f(\\d+)\x1f")
NAME_PATTERN = re.compile(r"^[A-Za-z][A-Za-z0-9_.-]*$")


def validate_parameters_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Validate a JSON Schema object declaration for a custom tool."""
    if not isinstance(schema, dict):
        raise BadRequestError("parameters_schema 必须是 JSON 对象")
    if not schema:
        return {"type": "object", "properties": {}}
    schema_type = schema.get("type")
    if schema_type is not None and schema_type != "object":
        raise BadRequestError("parameters_schema.type 必须为 object")
    properties = schema.get("properties", {})
    if not isinstance(properties, dict):
        raise BadRequestError("parameters_schema.properties 必须是对象")
    for key, prop in properties.items():
        if not isinstance(key, str) or not key:
            raise BadRequestError("parameters_schema.properties 的键必须是非空字符串")
        if not isinstance(prop, dict):
            raise BadRequestError(f"参数 {key!r} 的 Schema 必须是对象")
    required = schema.get("required", [])
    if not isinstance(required, list) or any(not isinstance(item, str) for item in required):
        raise BadRequestError("parameters_schema.required 必须是字符串数组")
    unknown_required = [item for item in required if properties and item not in properties]
    if unknown_required:
        raise BadRequestError(
            f"parameters_schema.required 引用了未声明的参数：{', '.join(unknown_required)}"
        )
    normalized = dict(schema)
    normalized.setdefault("type", "object")
    normalized.setdefault("properties", properties)
    if len(json.dumps(normalized, ensure_ascii=False)) > 60_000:
        raise BadRequestError("parameters_schema 过大")
    return normalized


def validate_command_template(template: str, schema: dict[str, Any]) -> tuple[list[str], list[str]]:
    """Validate an argv-style command template and return (tokens, placeholders)."""
    cleaned = template.strip()
    if not cleaned:
        raise BadRequestError("command_template 不能为空")
    if len(cleaned) > 8000:
        raise BadRequestError("command_template 过长")
    placeholder_names = [match.group(1) for match in PLACEHOLDER_RE.finditer(cleaned)]
    stripped = PLACEHOLDER_RE.sub("", cleaned)
    forbidden = sorted({char for char in stripped if char in _FORBIDDEN_SHELL_CHARS})
    if forbidden:
        readable = " ".join(repr(char) for char in forbidden)
        raise BadRequestError(
            f"command_template 不支持 Shell 元字符（{readable}），请使用参数占位符与 argv 方式"
        )
    sentinelized = _sentinelize_known(cleaned)
    try:
        tokens = shlex.split(sentinelized)
    except ValueError as exc:
        raise BadRequestError(f"command_template 解析失败：{exc}") from exc
    if not tokens:
        raise BadRequestError("command_template 缺少可执行程序")
    first = tokens[0]
    if _SENTINEL_RE.search(first):
        raise BadRequestError("command_template 的首个令牌必须是具体的可执行程序")
    executable = first.rsplit("/", 1)[-1].lower()
    if executable in _SHELL_BINARIES:
        raise BadRequestError(
            "自定义工具不允许通过 Shell 解释器执行；请直接指定可执行程序并传入参数"
        )
    properties = schema.get("properties") if isinstance(schema, dict) else None
    prop_names = set(properties.keys()) if isinstance(properties, dict) else set()
    if prop_names:
        undeclared = [name for name in placeholder_names if name not in prop_names]
        if undeclared:
            names = ", ".join(sorted(set(undeclared)))
            raise BadRequestError(
                f"command_template 使用了未在 parameters_schema 中声明的参数：{names}"
            )
    return tokens, placeholder_names


def _sentinelize_known(template: str) -> str:
    counter = {"index": 0}

    def _replace(match: re.Match[str]) -> str:
        index = counter["index"]
        counter["index"] += 1
        return _SENTINEL.format(index)

    return PLACEHOLDER_RE.sub(_replace, template)


def _sentinelize_with_names(template: str) -> tuple[str, list[str]]:
    names: list[str] = []
    counter = {"index": 0}

    def _replace(match: re.Match[str]) -> str:
        index = counter["index"]
        counter["index"] += 1
        names.append(match.group(1))
        return _SENTINEL.format(index)

    return PLACEHOLDER_RE.sub(_replace, template), names


def validate_custom_tool_definition(
    *,
    name: str,
    schema: dict[str, Any],
    command_template: str,
) -> tuple[dict[str, Any], list[str]]:
    """Full validation used by the API before persisting a custom tool."""
    cleaned_name = name.strip()
    if not NAME_PATTERN.match(cleaned_name):
        raise BadRequestError("工具名称需以字母开头，仅包含字母、数字、点、下划线与连字符")
    if cleaned_name in _RESERVED_TOOL_NAMES or cleaned_name.startswith("mcp."):
        raise BadRequestError(f"工具名称 {cleaned_name!r} 与系统内置工具或 MCP 命名空间冲突")
    normalized_schema = validate_parameters_schema(schema)
    tokens, placeholders = validate_command_template(command_template, normalized_schema)
    del tokens
    return normalized_schema, placeholders


def _value_to_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return value
    if isinstance(value, (int, float)):
        return str(value)
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def render_command_template(
    template: str, schema: dict[str, Any], arguments: dict[str, Any]
) -> list[str]:
    """Render ``arguments`` into an argv vector (no shell interpretation)."""
    if not isinstance(arguments, dict):
        raise ValueError("tool arguments must be a JSON object")
    normalized = validate_parameters_schema(schema)
    required = normalized.get("required") or []
    missing = [
        key for key in required if key not in arguments or arguments.get(key) is None
    ]
    if missing:
        raise ValueError(f"missing required tool argument(s): {', '.join(missing)}")
    sentinelized, names = _sentinelize_with_names(template.strip())
    try:
        tokens = shlex.split(sentinelized)
    except ValueError as exc:
        raise ValueError(f"invalid command template: {exc}") from exc
    values = [
        _value_to_text(arguments.get(name)) if name in arguments else "" for name in names
    ]
    rendered: list[str] = []
    for token in tokens:
        pieces: list[str] = []
        cursor = 0
        for match in _SENTINEL_RE.finditer(token):
            pieces.append(token[cursor : match.start()])
            index = int(match.group(1))
            if 0 <= index < len(values):
                pieces.append(values[index])
            cursor = match.end()
        pieces.append(token[cursor:])
        rendered.append("".join(pieces))
    if not rendered or not rendered[0]:
        raise ValueError("rendered command is empty")
    return rendered


def build_custom_tool_spec(
    *,
    tool_id: str,
    name: str,
    description: str,
    parameters_schema: dict[str, Any],
    command_template: str,
    requires_active_mode: bool,
) -> ToolSpec:
    """Create a ToolSpec for a custom sandbox tool."""
    schema = validate_parameters_schema(parameters_schema or {})
    return ToolSpec(
        name=name,
        description=description or f"Custom sandbox tool {name}",
        input_schema=schema,
        permission=PERMISSION_ACTIVE_VERIFY if requires_active_mode else PERMISSION_READ_ONLY,
        timeout_seconds=120.0,
        executor="custom_tool",
        metadata={
            "custom_tool_id": tool_id,
            "command_template": command_template,
            "parameters_schema": schema,
            "requires_active_mode": bool(requires_active_mode),
        },
    )
