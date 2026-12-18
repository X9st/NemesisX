"""Service metadata endpoint using the v1 response envelope."""

from __future__ import annotations

from fastapi import APIRouter, Request
from pydantic import BaseModel

from app import __version__
from app.core.config import get_settings
from app.core.request_context import get_request_id

router = APIRouter(tags=["meta"])


class MetaData(BaseModel):
    """Service identity block inside the response envelope."""

    name: str
    version: str
    environment: str


class ResponseMeta(BaseModel):
    """Per-request tracing metadata attached to every v1 response."""

    request_id: str


class MetaEnvelope(BaseModel):
    """Response envelope for ``GET /api/v1/meta``."""

    data: MetaData
    meta: ResponseMeta


@router.get("/meta", response_model=MetaEnvelope, summary="Service metadata")
async def read_meta(request: Request) -> MetaEnvelope:
    """Return service name, version and environment in the v1 envelope shape."""
    settings = get_settings()
    return MetaEnvelope(
        data=MetaData(name="NemesisX", version=__version__, environment=settings.app_env),
        meta=ResponseMeta(request_id=get_request_id(request)),
    )
