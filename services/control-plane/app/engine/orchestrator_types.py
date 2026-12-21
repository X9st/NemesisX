"""Shared configuration and result types for the orchestrator."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True)
class OrchestratorConfig:
    # 0 means unlimited steps (0 / None for Token budget means unlimited too).
    max_steps: int = 0
    # 0 / None means unlimited Token budget (only usage is recorded).
    max_tokens: int = 0
    # Controlled concurrency for planner-dispatched exploration branches (1..5).
    max_concurrency: int = 3
    # Hard cap on exploration branches per engagement (1..12, default 8).
    max_branches: int = 8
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
