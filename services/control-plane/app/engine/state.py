"""Pydantic checkpoint state contract from docs/03 §3.1."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel, Field

from app.engine.session_state import SessionState

SCHEMA_VERSION = "1.0"
MAX_WORKING_MEMORY_CHARS = 12_000

RESUME_SYSTEM_NOTICE = (
    "[系统通知] 任务已恢复执行，当前无 Token 预算限制，"
    "请忽略此前的停止/预算耗尽提示，继续深入测试未完成的攻击面。"
)

_WRAPUP_PREFIX_RE = re.compile(
    r"Wrap-up\s*\([^)]*\)\s*after\s+\d+\s+steps?\.\s*"
    r"Remaining goals\s*:\s*.*?\.\s*",
    re.IGNORECASE | re.DOTALL,
)
_STALE_STOP_CLAUSE_RE = re.compile(
    r"[^。\n]*(?:TOKEN_BUDGET_EXCEEDED|TOKEN_BUDGET_EXHAUSTED)[^。\n]*[。.]?",
    re.IGNORECASE,
)


class CheckpointStateSnapshot(BaseModel):
    """Serializable state frozen into every checkpoint_nodes.state_snapshot."""

    schema_version: str = SCHEMA_VERSION
    active_goals: list[str] = Field(default_factory=list)
    auth_context: dict[str, str] = Field(default_factory=dict)
    working_memory_summary: str = ""
    discovered_endpoint_ids: list[str] = Field(default_factory=list)
    attempted_action_hashes: list[str] = Field(default_factory=list)
    # Normalized replay_http request identities (method + URL + headers/body)
    # used to block semantically identical requests (e.g. /index.html vs /?_r=).
    attempted_request_keys: list[str] = Field(default_factory=list)
    # High-value clues extracted from HTTP responses (scripts, apiURL, forms...).
    discovered_clues: list[dict[str, str]] = Field(default_factory=list)
    step_count: int = 0
    branch_token_usage: int = 0
    branch_input_tokens: int = 0
    branch_cached_tokens: int = 0
    branch_output_tokens: int = 0
    # Origin-scoped cookies / auth headers automatically maintained from tool
    # responses and replayed on subsequent same-origin requests.
    session_state: SessionState = Field(default_factory=SessionState)


def action_hash(tool_name: str, arguments: Mapping[str, Any]) -> str:
    """Normalized SHA-256 hash of a tool call used for loop detection."""
    canonical = json.dumps(
        {"tool": tool_name, "arguments": arguments},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def apply_resume_context(snapshot: CheckpointStateSnapshot) -> None:
    """Clean stale stop/budget-exhausted markers and append the resume notice.

    Called whenever an engagement is re-queued (continue / retry / budget lift /
    human intervention) so the planner is not biased by a previous wrap-up.
    """
    memory = snapshot.working_memory_summary or ""
    memory = memory.replace(RESUME_SYSTEM_NOTICE, "")
    while True:
        cleaned = _WRAPUP_PREFIX_RE.sub("", memory, count=1).strip()
        if cleaned == memory:
            break
        memory = cleaned
    memory = _STALE_STOP_CLAUSE_RE.sub("", memory)
    for phrase in (
        "原因：会话 token 预算耗尽",
        "原因: 会话 token 预算耗尽",
        "会话 token 预算耗尽",
        "会话 Token 预算耗尽",
        "原因：会话 Token 预算耗尽",
    ):
        memory = memory.replace(phrase, "")
    memory = re.sub(r"[（(]\s*[)）]", "", memory)
    memory = re.sub(r"\n{3,}", "\n\n", memory).strip()
    combined = f"{memory}\n{RESUME_SYSTEM_NOTICE}" if memory else RESUME_SYSTEM_NOTICE
    snapshot.working_memory_summary = combined[-MAX_WORKING_MEMORY_CHARS:]
