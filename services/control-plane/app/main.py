"""FastAPI application factory for the NemesisX control plane."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.api.health import router as health_router
from app.api.meta import router as meta_router
from app.core.config import Settings, get_settings

API_V1_PREFIX = "/api/v1"


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Lifecycle hook.

    Milestone 0 intentionally opens no external connections (PostgreSQL, NATS,
    S3) on startup so the skeleton boots without infrastructure running.
    """
    yield


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the FastAPI application with CORS and routers wired up."""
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

    application.include_router(health_router)
    application.include_router(meta_router, prefix=API_V1_PREFIX)
    return application


app = create_app()
