"""Validation and normalization for execute_tool sandbox arguments."""

from __future__ import annotations

import json
import re

TOOL_ARGS_HINT = (
    'execute_tool 的 arguments_json 必须为 JSON 字符串数组（如 ["-sS", "https://example.com"]）'
    '或 {"args": ["-sS", "https://example.com"]}；请将命令拆分为独立 argv 参数，'
    '禁止 {"command": "..."} Shell 字符串、管道与重定向。'
)
_SHELL_BINARIES = frozenset({"sh", "bash", "zsh", "dash", "ksh", "/bin/sh", "/bin/bash"})
_SHELL_FLAGS = frozenset({"-c", "--command"})


def validate_tool_arguments_json(tool_name: str, raw: object) -> tuple[str | None, str | None]:
    """Return (normalized ``{"args": [...]}`` JSON, error message)."""
    if isinstance(raw, dict):
        text = json.dumps(raw, ensure_ascii=False)
    else:
        text = str(raw or "")
    trimmed = text.strip()
    if not trimmed or trimmed == "null":
        return "", None
    try:
        parsed = json.loads(trimmed)
    except json.JSONDecodeError as exc:
        return None, f"arguments_json JSON 解析失败（{exc.msg}）。{TOOL_ARGS_HINT}"
    args_value: object
    if isinstance(parsed, list):
        args_value = parsed
    elif isinstance(parsed, dict):
        if "args" in parsed:
            args_value = parsed["args"]
        elif "command" in parsed or "cmd" in parsed:
            return (
                None,
                '检测到 {"command": "..."} Shell 命令字符串格式，已拒绝执行；' + TOOL_ARGS_HINT,
            )
        else:
            return None, 'arguments_json 对象必须包含 args 字段。' + TOOL_ARGS_HINT
    else:
        return None, 'arguments_json 必须是 JSON 数组或 {"args": [...]}。' + TOOL_ARGS_HINT
    if not isinstance(args_value, list) or any(
        isinstance(item, bool) or not isinstance(item, (str, int, float))
        for item in args_value
    ):
        return None, "args 必须为字符串数组。" + TOOL_ARGS_HINT
    normalized = [str(item) for item in args_value]
    if any("\x00" in item or "\n" in item or "\r" in item for item in normalized):
        return None, "args 参数不得包含空字节或换行符。" + TOOL_ARGS_HINT
    binary = (tool_name or "").strip().lower()
    if binary in _SHELL_BINARIES and any(flag in _SHELL_FLAGS for flag in normalized):
        return (
            None,
            "禁止通过 bash -c 等 Shell 字符串执行命令，请直接调用具体安全工具并传入独立 argv 参数。"
            + TOOL_ARGS_HINT,
        )
    if re.search(r"(^|[;&|])\s*(sudo|su)\b", " ".join(normalized)):
        return None, "禁止在沙箱内提权执行命令。" + TOOL_ARGS_HINT
    return json.dumps({"args": normalized}, ensure_ascii=False), None
