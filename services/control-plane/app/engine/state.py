"""Pydantic checkpoint state contract from docs/03 §3.1."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel, Field

SCHEMA_VERSION = "1.0"


class CheckpointStateSnapshot(BaseModel):
    """Serializable state frozen into every checkpoint_nodes.state_snapshot."""

    schema_version: str = SCHEMA_VERSION
    active_goals: list[str] = Field(default_factory=list)
    auth_context: dict[str, str] = Field(default_factory=dict)
    working_memory_summary: str = ""
    discovered_endpoint_ids: list[str] = Field(default_factory=list)
    attempted_action_hashes: list[str] = Field(default_factory=list)
    step_count: int = 0
    branch_token_usage: int = 0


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
