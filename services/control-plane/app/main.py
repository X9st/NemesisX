"""FastAPI application factory for the NemesisX control plane."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.api.assets import router as assets_router
from app.api.audit_logs import router as audit_logs_router
from app.api.auth import router as auth_router
from app.api.health import router as health_router
from app.api.members import router as members_router
from app.api.meta import router as meta_router
from app.api.secrets import router as secrets_router
from app.api.workspaces import router as workspaces_router
from app.core.config import Settings, get_settings
from app.core.errors import register_exception_handlers
from app.core.middleware import RequestIDMiddleware

API_V1_PREFIX = "/api/v1"


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Lifecycle hook.

    No external connections are opened on startup so /healthz works without
    infrastructure; database sessions are created lazily per request.
    """
    yield


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the FastAPI application with middleware, errors and routers."""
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
        allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
        expose_headers=["X-Request-ID"],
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
        assets_router,
        audit_logs_router,
    ):
        application.include_router(router, prefix=API_V1_PREFIX)
    return application


app = create_app()
