"""FastAPI application factory for the NemesisX control plane."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.api.archive import engagement_router as archive_engagement_router
from app.api.archive import workspace_router as archive_workspace_router
from app.api.assets import router as assets_router
from app.api.audit_logs import router as audit_logs_router
from app.api.auth import router as auth_router
from app.api.builtin_tools import router as builtin_tools_router
from app.api.custom_tools import router as custom_tools_router
from app.api.engagement_attachments import (
    engagement_router as attachment_engagement_router,
)
from app.api.engagement_branches import (
    engagement_branches_router,
)
from app.api.engagement_deletion import (
    engagement_router as deletion_engagement_router,
)
from app.api.engagement_interventions import (
    engagement_router as intervention_engagement_router,
)
from app.api.engagement_planning import (
    engagement_router as planning_engagement_router,
)
from app.api.engagement_scope_rules import (
    engagement_router as scope_rules_engagement_router,
)
from app.api.engagements import engagement_router
from app.api.engagements import workspace_router as workspace_engagements_router
from app.api.events import router as events_router
from app.api.findings import router as findings_router
from app.api.findings import workspace_router as workspace_findings_router
from app.api.health import router as health_router
from app.api.llm_endpoints import router as llm_endpoints_router
from app.api.llm_endpoints import workspace_router as workspace_llm_endpoints_router
from app.api.mcp_servers import router as mcp_servers_router
from app.api.members import router as members_router
from app.api.meta import router as meta_router
from app.api.notifications import router as notifications_router
from app.api.notifications import workspace_router as workspace_notifications_router
from app.api.overview import router as overview_router
from app.api.playbooks import router as playbooks_router
from app.api.playbooks import workspace_router as workspace_playbooks_router
from app.api.replay import router as replay_router
from app.api.retests import router as retests_router
from app.api.runners import router as runners_router
from app.api.runners import token_router as runner_tokens_router
from app.api.runners import workspace_router as workspace_runners_router
from app.api.secrets import router as secrets_router
from app.api.skills import router as skills_router
from app.api.workspaces import router as workspaces_router
from app.core.config import Settings, get_settings
from app.core.errors import register_exception_handlers
from app.core.middleware import RequestIDMiddleware
from app.core.pki import get_pki
from app.domain.services.builtin_skills import sync_builtin_skills_for_all_workspaces
from app.domain.services.runner_token_service import ensure_auto_bootstrap_token
from app.engine.runtime import EngineRuntime, build_engine_runtime
from app.events import connect_event_bus
from app.infra.evidence_store import create_evidence_store
from app.infra.runner_grpc import GrpcEndpoints, start_control_plane_grpc
from app.notify import NotificationBridge, NotificationDispatcher

logger = logging.getLogger(__name__)

API_V1_PREFIX = "/api/v1"


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    """Start the event bus, optional embedded gRPC servers and clean shutdown."""
    engine: EngineRuntime = application.state.engine
    settings: Settings = getattr(application.state, "settings", engine.settings)
    bus = await connect_event_bus(settings)
    engine.events = bus
    application.state.event_bus = bus

    if settings.runner_auto_bootstrap_token.strip():
        try:
            await ensure_auto_bootstrap_token(
                engine.session_factory(), settings.runner_auto_bootstrap_token
            )
            logger.info("runner auto-bootstrap token is active")
        except Exception as exc:  # pragma: no cover - startup resilience
            logger.warning("failed to provision runner auto-bootstrap token: %s", exc)

    try:
        synced = await sync_builtin_skills_for_all_workspaces(engine.session_factory())
        logger.info("built-in skills synchronized for %s workspace(s)", synced)
    except Exception as exc:  # pragma: no cover - startup resilience
        logger.warning("failed to synchronize built-in skills: %s", exc)

    bridge: NotificationBridge | None = None
    if settings.notification_auto_dispatch:
        bridge = NotificationBridge(
            bus,
            engine.session_factory(),
            dispatcher=NotificationDispatcher(
                timeout=settings.notification_timeout_seconds
            ),
            timeout=settings.notification_timeout_seconds,
        )
        await bridge.start()
        application.state.notification_bridge = bridge

    grpc_endpoints: GrpcEndpoints | None = None
    if settings.grpc_embed_enabled and engine.hub is not None:
        pki = get_pki(
            settings.pki_dir,
            settings.runner_cert_ttl_days,
            tuple(settings.grpc_tls_extra_sans),
        )
        store = create_evidence_store(settings)
        if settings.grpc_mtls_port:
            mtls_port = settings.grpc_mtls_port
        else:
            mtls_port = settings.grpc_port + 1 if settings.grpc_port else 0
        grpc_endpoints = await start_control_plane_grpc(
            session_factory=engine.session_factory(),
            pki=pki,
            hub=engine.hub,
            evidence_store=store,
            host=settings.grpc_host,
            enrollment_port=settings.grpc_port,
            mtls_port=mtls_port,
            events=bus,
            advertise_host=settings.grpc_advertise_host or None,
        )
        application.state.grpc_endpoints = grpc_endpoints
    try:
        yield
    finally:
        if bridge is not None:
            await bridge.stop()
            application.state.notification_bridge = None
        if grpc_endpoints is not None:
            await grpc_endpoints.stop(grace=0.5)
            application.state.grpc_endpoints = None
        await bus.close_quietly()
        await engine.aclose()


def create_app(
    settings: Settings | None = None, engine: EngineRuntime | None = None
) -> FastAPI:
    """Build the FastAPI application with middleware, errors, routers and engine."""
    config = settings if settings is not None else get_settings()
    application = FastAPI(
        title="NemesisX Control Plane",
        description="Control plane API for the NemesisX security assessment platform",
        version=__version__,
        lifespan=lifespan,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=config.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID", "Last-Event-ID"],
        expose_headers=["X-Request-ID", "X-Archive-Sha256", "Content-Disposition"],
        max_age=86400,
    )
    application.add_middleware(RequestIDMiddleware)
    register_exception_handlers(application)

    application.include_router(health_router)
    for router in (
        meta_router,
        auth_router,
        workspaces_router,
        members_router,
        secrets_router,
        skills_router,
        builtin_tools_router,
        mcp_servers_router,
        custom_tools_router,
        assets_router,
        audit_logs_router,
        workspace_engagements_router,
        engagement_router,
        engagement_branches_router,
        deletion_engagement_router,
        attachment_engagement_router,
        intervention_engagement_router,
        planning_engagement_router,
        scope_rules_engagement_router,
        events_router,
        replay_router,
        workspace_findings_router,
        findings_router,
        retests_router,
        workspace_playbooks_router,
        playbooks_router,
        workspace_runners_router,
        runner_tokens_router,
        runners_router,
        workspace_llm_endpoints_router,
        llm_endpoints_router,
        workspace_notifications_router,
        notifications_router,
        archive_engagement_router,
        archive_workspace_router,
        overview_router,
    ):
        application.include_router(router, prefix=API_V1_PREFIX)
    resolved_engine = engine if engine is not None else build_engine_runtime(config)
    application.state.engine = resolved_engine
    application.state.settings = config
    application.state.event_bus = resolved_engine.events
    return application


app = create_app()
