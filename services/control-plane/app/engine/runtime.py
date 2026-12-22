"""Engine runtime container wiring router, tools, memory, gateway and orchestrator."""

from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.engine.llm_router import ModelRouter
from app.engine.memory import Embedder, HashEmbedder
from app.engine.orchestrator import Orchestrator, OrchestratorConfig, RunSummary
from app.engine.roles import SideQuestionRole
from app.engine.runner_bridge import HubRunnerGateway, RunnerGateway
from app.engine.tools import ToolRegistry, build_default_tool_registry
from app.events import EventBus, new_memory_bus
from app.infra.db import get_sessionmaker
from app.infra.runner_hub import RunnerSessionHub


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

    def make_orchestrator(self) -> Orchestrator:
        return Orchestrator(
            session_factory=self.session_factory(),
            router=self.router,
            tools=self.tools,
            gateway=self.gateway,
            embedder=self.embedder,
            config=self.config,
            events=self.events,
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
        orchestrator = self.make_orchestrator()
        key = f"{engagement_id}:main:{uuid.uuid4().hex[:6]}"
        return self._spawn(key, orchestrator.run_branch(engagement_id, branch_name="main"))

    def start_wave_review(self, engagement_id: uuid.UUID) -> asyncio.Task[RunSummary]:
        orchestrator = self.make_orchestrator()
        key = f"{engagement_id}:main:review:{uuid.uuid4().hex[:6]}"
        return self._spawn(key, orchestrator.run_wave_review(engagement_id))

    def start_branch(
        self,
        engagement_id: uuid.UUID,
        *,
        start_checkpoint_id: uuid.UUID,
        branch_name: str,
        instruction_override: str | None = None,
    ) -> asyncio.Task[RunSummary]:
        orchestrator = self.make_orchestrator()
        key = f"{engagement_id}:{branch_name}:{uuid.uuid4().hex[:6]}"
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

    async def aclose(self) -> None:
        pending = [task for task in self._tasks.values() if not task.done()]
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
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
