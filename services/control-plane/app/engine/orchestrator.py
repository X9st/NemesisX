"""Multi-agent DAG orchestrator (Strategist / Operator / Verifier / Compactor)."""

from __future__ import annotations

import uuid
from collections.abc import Callable

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.engine.llm_router import ModelRouter
from app.engine.memory import Embedder, HashEmbedder
from app.engine.orchestrator_branch import run_branch_once
from app.engine.orchestrator_budget import OrchestratorBudgetMixin
from app.engine.orchestrator_guards import (
    OrchestratorGuardsMixin,
)
from app.engine.orchestrator_lifecycle import OrchestratorLifecycleMixin
from app.engine.orchestrator_queue import OrchestratorQueueMixin
from app.engine.orchestrator_tools import OrchestratorToolsMixin
from app.engine.orchestrator_types import OrchestratorConfig, RunSummary
from app.engine.roles import (
    CompactorRole,
    OperatorRole,
    StrategistRole,
    VerifierRole,
)
from app.engine.runner_bridge import RunnerGateway
from app.engine.tools import ToolRegistry
from app.events import EventBus

_TERMINAL_TOKEN_REASON = "TOKEN_BUDGET_EXCEEDED"
_TERMINAL_STEP_REASON = "MAX_STEPS_EXCEEDED"
__all__ = ["Orchestrator", "OrchestratorConfig", "RunSummary"]


class Orchestrator(
    OrchestratorBudgetMixin,
    OrchestratorGuardsMixin,
    OrchestratorQueueMixin,
    OrchestratorLifecycleMixin,
    OrchestratorToolsMixin,
):
    """Process-internal async DAG state machine driving the four agent roles."""

    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        router: ModelRouter,
        tools: ToolRegistry,
        gateway: RunnerGateway,
        embedder: Embedder | None = None,
        config: OrchestratorConfig | None = None,
        events: EventBus | None = None,
        other_active_run_checker: Callable[[uuid.UUID], bool] | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._router = router
        self._tools = tools
        self._gateway = gateway
        self._embedder: Embedder = embedder or HashEmbedder()
        self._config = config or OrchestratorConfig()
        self._events = events
        self._other_active_run_checker = other_active_run_checker
        self._strategist = StrategistRole(router)
        self._operator = OperatorRole(router)
        self._verifier = VerifierRole(router)
        self._compactor = CompactorRole(router)

    # -- public entrypoints ----------------------------------------------
    async def _run_branch_once(
        self,
        engagement_id: uuid.UUID,
        *,
        start_checkpoint_id: uuid.UUID | None = None,
        branch_name: str | None = None,
        instruction_override: str | None = None,
    ) -> RunSummary:
        return await run_branch_once(
            self,
            engagement_id,
            start_checkpoint_id=start_checkpoint_id,
            branch_name=branch_name,
            instruction_override=instruction_override,
        )

    # -- branch preparation ----------------------------------------------
