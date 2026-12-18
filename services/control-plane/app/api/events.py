"""Server-Sent Events stream for engagement timelines with resume support."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import uuid
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import StreamingResponse

from app.api.deps import EngagementContext, get_engine, require_engagement_permission
from app.core.rbac import Permission
from app.events import Event, EventBus

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/engagements", tags=["events"])


async def event_stream(
    bus: EventBus,
    engagement_id: str,
    *,
    last_event_id: str | None,
    keepalive_seconds: float,
    max_events: int | None = None,
) -> AsyncIterator[str]:
    """Turn a bus subscription into SSE frames with keepalive comments."""
    queue: asyncio.Queue[Event | None] = asyncio.Queue(maxsize=2000)

    async def _pump() -> None:
        try:
            async for event in bus.subscribe(engagement_id, last_event_id):
                await queue.put(event)
        except asyncio.CancelledError:
            raise
        except Exception:  # pragma: no cover - defensive pump guard
            logger.warning("event subscription failed for %s", engagement_id, exc_info=True)
        finally:
            with contextlib.suppress(Exception):
                await queue.put(None)

    pump = asyncio.create_task(_pump())
    try:
        yield "retry: 3000\n\n"
        sent = 0
        while max_events is None or sent < max_events:
            try:
                item = await asyncio.wait_for(queue.get(), timeout=keepalive_seconds)
            except TimeoutError:
                yield ": keepalive\n\n"
                continue
            if item is None:
                break
            yield item.to_sse()
            sent += 1
    finally:
        pump.cancel()
        with contextlib.suppress(BaseException):
            await pump


@router.get(
    "/{engagement_id}/events",
    response_class=StreamingResponse,
    responses={
        200: {
            "content": {"text/event-stream": {}},
            "description": (
                "Server-Sent Events: checkpoint.created, traffic.telemetry, "
                "tool.output.chunk, finding.discovered, gateway.alert, engagement.status"
            ),
        }
    },
)
async def stream_engagement_events(
    engagement_id: uuid.UUID,
    request: Request,
    last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
    last_event_id_query: str | None = Query(default=None, alias="last_event_id"),
    max_events: int | None = Query(default=None, ge=1, le=5000),
    ctx: EngagementContext = Depends(require_engagement_permission(Permission.WORKSPACE_READ)),
) -> StreamingResponse:
    """Stream live events for an engagement, resuming after ``Last-Event-ID``."""
    del engagement_id
    engine = get_engine(request)
    resume = (last_event_id or last_event_id_query or "").strip() or None
    generator = event_stream(
        engine.events,
        str(ctx.engagement.id),
        last_event_id=resume,
        keepalive_seconds=engine.settings.sse_keepalive_seconds,
        max_events=max_events,
    )
    headers: dict[str, Any] = {
        "Cache-Control": "no-cache, no-transform",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",
    }
    return StreamingResponse(generator, media_type="text/event-stream", headers=headers)
