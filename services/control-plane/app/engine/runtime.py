"""Engine runtime container wiring router, tools, memory, gateway and orchestrator."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.domain.enums import EngagementStatus
from app.domain.models.engagement import Engagement
from app.engine.llm_router import ModelRouter
from app.engine.memory import Embedder, HashEmbedder
from app.engine.orchestrator import Orchestrator, OrchestratorConfig, RunSummary
from app.engine.roles import SideQuestionRole
from app.engine.runner_bridge import HubRunnerGateway, RunnerGateway
from app.engine.tools import ToolRegistry, build_default_tool_registry
from app.events import EVENT_ENGAGEMENT_STATUS, EventBus, new_memory_bus
from app.infra.db import get_sessionmaker
from app.infra.runner_hub import RunnerSessionHub


class ActiveRunExistsError(RuntimeError):
    """Raised when an engagement already has an active orchestrator task."""


@dataclass
class EngineRuntime:
    """Per-application container for Milestone 3 engine services."""

    settings: Settings
    router: ModelRouter
    embedder: Embedder
    tools: ToolRegistry
    gateway: RunnerGateway
    config: OrchestratorConfig = field(default_factory=OrchestratorConfig)
    hub: RunnerSessionHub | None = None
    events: EventBus = field(default_factory=new_memory_bus)
    _tasks: dict[str, asyncio.Task[RunSummary]] = field(default_factory=dict)

    def session_factory(self) -> async_sessionmaker[AsyncSession]:
        return get_sessionmaker(self.settings.database_url)

    def side_role(self) -> SideQuestionRole:
        return SideQuestionRole(self.router)

    def has_active_run(
        self, engagement_id: uuid.UUID, *, exclude_key: str | None = None
    ) -> bool:
        prefix = f"{engagement_id}:"
        return any(
            key.startswith(prefix) and key != exclude_key and not task.done()
            for key, task in list(self._tasks.items())
        )

    def make_orchestrator(self, *, run_key: str | None = None) -> Orchestrator:
        checker: Callable[[uuid.UUID], bool] | None = None
        if run_key is not None:
            checker = lambda engagement_id: self.has_active_run(  # noqa: E731
                engagement_id, exclude_key=run_key
            )
        return Orchestrator(
            session_factory=self.session_factory(),
            router=self.router,
            tools=self.tools,
            gateway=self.gateway,
            embedder=self.embedder,
            config=self.config,
            events=self.events,
            other_active_run_checker=checker,
        )

    def _spawn(self, key: str, coroutine: Any) -> asyncio.Task[RunSummary]:
        task: asyncio.Task[RunSummary] = asyncio.create_task(coroutine)

        def _cleanup(finished: asyncio.Task[RunSummary]) -> None:
            if self._tasks.get(key) is finished:
                self._tasks.pop(key, None)

        self._tasks[key] = task
        task.add_done_callback(_cleanup)
        return task

    def start_engagement(self, engagement_id: uuid.UUID) -> asyncio.Task[RunSummary]:
        if self.has_active_run(engagement_id):
            raise ActiveRunExistsError(
                f"engagement {engagement_id} already has an active orchestrator"
            )
        key = f"{engagement_id}:main:{uuid.uuid4().hex[:6]}"
        orchestrator = self.make_orchestrator(run_key=key)
        return self._spawn(key, orchestrator.run_branch(engagement_id, branch_name="main"))

    def start_wave_review(self, engagement_id: uuid.UUID) -> asyncio.Task[RunSummary]:
        key = f"{engagement_id}:main:review:{uuid.uuid4().hex[:6]}"
        orchestrator = self.make_orchestrator(run_key=key)
        return self._spawn(key, orchestrator.run_wave_review(engagement_id))

    def start_branch(
        self,
        engagement_id: uuid.UUID,
        *,
        start_checkpoint_id: uuid.UUID,
        branch_name: str,
        instruction_override: str | None = None,
    ) -> asyncio.Task[RunSummary]:
        key = f"{engagement_id}:{branch_name}:{uuid.uuid4().hex[:6]}"
        orchestrator = self.make_orchestrator(run_key=key)
        return self._spawn(
            key,
            orchestrator.run_branch(
                engagement_id,
                start_checkpoint_id=start_checkpoint_id,
                branch_name=branch_name,
                instruction_override=instruction_override,
            ),
        )

    async def cancel_engagement(self, engagement_id: uuid.UUID) -> bool:
        cancelled = False
        for key, task in list(self._tasks.items()):
            if key.startswith(f"{engagement_id}:") and not task.done():
                task.cancel()
                cancelled = True
        return cancelled

    async def _mark_active_engagements_paused(self, engagement_ids: set[uuid.UUID]) -> None:
        if not engagement_ids:
            return
        try:
            async with self.session_factory()() as session:
                rows = list(
                    (
                        await session.execute(
                            select(Engagement).where(Engagement.id.in_(engagement_ids))
                        )
                    )
                    .scalars()
                    .all()
                )
                changed: list[Engagement] = []
                for row in rows:
                    if row.status in {
                        EngagementStatus.COMPLETED,
                        EngagementStatus.FAILED,
                        EngagementStatus.CANCELLED,
                        EngagementStatus.ARCHIVED,
                        EngagementStatus.PAUSED,
                    }:
                        continue
                    row.status = EngagementStatus.PAUSED
                    row.terminal_reason = "SERVER_SHUTDOWN"
                    changed.append(row)
                await session.commit()
                for row in changed:
                    await self.events.publish(
                        str(row.id),
                        EVENT_ENGAGEMENT_STATUS,
                        {
                            "status": row.status.value,
                            "terminal_reason": row.terminal_reason,
                            "branch": "main",
                            "operation_mode": row.operation_mode.value,
                            "token_usage": dict(row.token_usage or {}),
                        },
                        workspace_id=str(row.workspace_id),
                    )
        except Exception:  # pragma: no cover - shutdown best effort
            return

    async def aclose(self) -> None:
        pending = [
            (key, task) for key, task in self._tasks.items() if not task.done()
        ]
        engagement_ids: set[uuid.UUID] = set()
        for key, _task in pending:
            raw = key.split(":", 1)[0]
            try:
                engagement_ids.add(uuid.UUID(raw))
            except ValueError:
                continue
        await self._mark_active_engagements_paused(engagement_ids)
        for _key, task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*(task for _key, task in pending), return_exceptions=True)
        self._tasks.clear()
        await self.router.aclose()
        await self.events.close_quietly()


def build_engine_runtime(
    settings: Settings | None = None,
    *,
    router: ModelRouter | None = None,
    gateway: RunnerGateway | None = None,
    hub: RunnerSessionHub | None = None,
    embedder: Embedder | None = None,
    tools: ToolRegistry | None = None,
    config: OrchestratorConfig | None = None,
    events: EventBus | None = None,
) -> EngineRuntime:
    """Construct the default engine runtime (no network/DB work at build time)."""
    resolved_settings = settings or get_settings()
    resolved_hub = hub or RunnerSessionHub()
    factory = get_sessionmaker(resolved_settings.database_url)
    resolved_router = router or ModelRouter(session_factory=factory)
    resolved_gateway = gateway or HubRunnerGateway(resolved_hub, session_factory=factory)
    return EngineRuntime(
        settings=resolved_settings,
        router=resolved_router,
        embedder=embedder or HashEmbedder(),
        tools=tools or build_default_tool_registry(),
        gateway=resolved_gateway,
        config=config or OrchestratorConfig(),
        hub=resolved_hub,
        events=events or new_memory_bus(resolved_settings),
    )
