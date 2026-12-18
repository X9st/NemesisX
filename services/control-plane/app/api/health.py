"""Liveness probe endpoint."""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from app import __version__
from app.core.config import get_settings

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    """Payload returned by ``GET /healthz``."""

    status: str
    service: str
    version: str


@router.get("/healthz", response_model=HealthResponse, summary="Liveness probe")
async def healthz() -> HealthResponse:
    """Report that the control plane process is up and serving requests."""
    settings = get_settings()
    return HealthResponse(status="ok", service=settings.app_name, version=__version__)
