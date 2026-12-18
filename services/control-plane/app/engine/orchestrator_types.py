"""Shared configuration and result types for the orchestrator."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True)
class OrchestratorConfig:
    max_steps: int = 12
    max_tokens: int = 100_000
    context_window_tokens: int = 128_000
    compact_threshold: float = 0.70
    step_timeout_seconds: float = 120.0
    repeated_action_limit: int = 3
    confidence_threshold: float = 0.5


@dataclass(slots=True)
class RunSummary:
    engagement_id: str
    branch_name: str
    status: str
    terminal_reason: str | None = None
    steps_executed: int = 0
    final_checkpoint_id: str | None = None
    findings_confirmed: int = 0
    final_summary: str = ""
