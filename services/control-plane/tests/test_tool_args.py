"""Validation of execute_tool arguments and control-plane sandbox dispatch."""

from __future__ import annotations

import json
import uuid
from types import SimpleNamespace

from app.engine.memory import HashEmbedder
from app.engine.orchestrator import Orchestrator, OrchestratorConfig
from app.engine.tool_args import TOOL_ARGS_HINT, validate_tool_arguments_json
from app.engine.tools import build_default_tool_registry
from app.infra.db import get_sessionmaker
from tests.engine_fakes import FakeGateway


def test_validate_tool_arguments_accepts_argv_formats() -> None:
    normalized, error = validate_tool_arguments_json("curl", '["-sS", "https://example.com/"]')
    assert error is None
    assert json.loads(normalized or "{}") == {"args": ["-sS", "https://example.com/"]}

    normalized, error = validate_tool_arguments_json(
        "curl", {"args": ["-sS", "https://example.com/?a=1&b=2"]}
    )
    assert error is None
    assert json.loads(normalized or "{}") == {
        "args": ["-sS", "https://example.com/?a=1&b=2"]
    }

    normalized, error = validate_tool_arguments_json("curl", "")
    assert normalized == "" and error is None


def test_validate_tool_arguments_rejects_command_shell_and_bad_json() -> None:
    normalized, error = validate_tool_arguments_json(
        "bash", '{"command":"curl -sS https://example.com"}'
    )
    assert normalized is None
    assert error is not None and '{"command": "..."}' in error
    assert TOOL_ARGS_HINT in error

    _, error = validate_tool_arguments_json("bash", r"""{"command": "echo \'x\'"}""")
    assert error is not None and "JSON 解析失败" in error

    _, error = validate_tool_arguments_json("bash", '["-c", "curl https://example.com"]')
    assert error is not None and "bash -c" in error

    _, error = validate_tool_arguments_json("curl", '["-sS\\nhttps://x"]')
    assert error is not None and "换行符" in error

    _, error = validate_tool_arguments_json("curl", '{"not_args": 1}')
    assert error is not None and "args" in error


async def test_execute_tool_validation_blocks_bad_args_before_runner() -> None:
    gateway = FakeGateway()
    orchestrator = Orchestrator(
        session_factory=get_sessionmaker(),
        router=SimpleNamespace(),  # type: ignore[arg-type]
        tools=build_default_tool_registry(),
        gateway=gateway,
        embedder=HashEmbedder(),
        config=OrchestratorConfig(),
    )
    spec = build_default_tool_registry().get("execute_tool")
    assert spec is not None
    engagement = SimpleNamespace(id=uuid.uuid4())

    bad = await orchestrator._execute_tool(
        engagement,  # type: ignore[arg-type]
        None,
        spec,
        {
            "tool_name": "bash",
            "arguments_json": '{"command": "curl -sS https://example.com"}',
        },
    )
    assert gateway.tool_calls == []
    assert bad["status_code"] == 0
    assert '{"command": "..."}' in bad["error"]
    assert bad["hint"] == bad["error"]

    good = await orchestrator._execute_tool(
        engagement,  # type: ignore[arg-type]
        None,
        spec,
        {
            "tool_name": "curl",
            "arguments_json": '["-sS", "https://example.com/?a=1&b=2"]',
        },
    )
    assert good["status"] == "TASK_STATUS_SUCCEEDED"
    assert len(gateway.tool_calls) == 1
    assert gateway.tool_calls[0]["arguments_json"] == json.dumps(
        {"args": ["-sS", "https://example.com/?a=1&b=2"]}, ensure_ascii=False
    )
