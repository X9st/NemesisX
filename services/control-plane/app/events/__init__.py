"""Event bus package: types, in-memory bus, NATS JetStream bus and factory."""

from __future__ import annotations

import contextlib
import logging

from app.core.config import Settings
from app.events.bus import EventBus, InMemoryEventBus
from app.events.nats_bus import NatsEventBus
from app.events.types import (
    EVENT_CHECKPOINT_CREATED,
    EVENT_ENGAGEMENT_STATUS,
    EVENT_FINDING_CONFIRMED,
    EVENT_FINDING_DISCOVERED,
    EVENT_GATEWAY_ALERT,
    EVENT_TOOL_OUTPUT_CHUNK,
    EVENT_TRAFFIC_TELEMETRY,
    EVENT_TYPES,
    Event,
)

logger = logging.getLogger(__name__)

__all__ = [
    "EVENT_CHECKPOINT_CREATED",
    "EVENT_ENGAGEMENT_STATUS",
    "EVENT_FINDING_CONFIRMED",
    "EVENT_FINDING_DISCOVERED",
    "EVENT_GATEWAY_ALERT",
    "EVENT_TOOL_OUTPUT_CHUNK",
    "EVENT_TRAFFIC_TELEMETRY",
    "EVENT_TYPES",
    "Event",
    "EventBus",
    "InMemoryEventBus",
    "NatsEventBus",
    "connect_event_bus",
    "new_memory_bus",
]


def new_memory_bus(settings: Settings | None = None) -> InMemoryEventBus:
    """Create the default in-process event bus."""
    max_events = settings.event_buffer_size if settings is not None else 2000
    return InMemoryEventBus(max_events=max_events)


async def connect_event_bus(settings: Settings) -> EventBus:
    """Build and start the configured event bus, degrading to memory if needed."""
    mode = settings.event_bus.strip().lower()
    if mode == "memory":
        bus = new_memory_bus(settings)
        await bus.start()
        return bus
    nats_bus = NatsEventBus(
        settings.nats_url,
        stream_name=settings.event_stream_name,
        subject_prefix=settings.event_subject_prefix,
    )
    try:
        await nats_bus.start()
        logger.info("event bus connected to NATS JetStream at %s", settings.nats_url)
        return nats_bus
    except Exception as exc:
        logger.warning(
            "NATS event bus unavailable at %s (%s); falling back to in-memory bus",
            settings.nats_url,
            exc,
        )
        with contextlib.suppress(Exception):
            await nats_bus.close()
        bus = new_memory_bus(settings)
        await bus.start()
        return bus
