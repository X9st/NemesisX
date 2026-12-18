"""Event bus abstraction and the in-process fallback implementation."""

from __future__ import annotations

import asyncio
import uuid
from abc import ABC, abstractmethod
from collections import deque
from collections.abc import AsyncIterator
from typing import Any

from app.events.types import Event, utc_now_iso


class EventBus(ABC):
    """Publish/subscribe contract shared by the memory and NATS backends."""

    @abstractmethod
    async def start(self) -> None:
        """Open external resources (no-op for the in-memory bus)."""

    @abstractmethod
    async def close(self) -> None:
        """Release external resources."""

    @abstractmethod
    async def publish(
        self,
        engagement_id: str | uuid.UUID | None,
        event_type: str,
        data: dict[str, Any],
        *,
        workspace_id: str | uuid.UUID | None = None,
    ) -> str:
        """Publish an event and return its stream id ("" when dropped)."""

    @abstractmethod
    def subscribe(
        self, engagement_id: str, last_event_id: str | None = None
    ) -> AsyncIterator[Event]:
        """Yield buffered + live events for an engagement in stream order."""

    @abstractmethod
    def subscribe_all(
        self, last_event_id: str | None = None, *, replay: bool = False
    ) -> AsyncIterator[Event]:
        """Yield events across every engagement (process-wide subscribers).

        ``replay=False`` starts at "now" (live only); ``replay=True`` replays
        the retained buffer from the beginning (or after ``last_event_id``).
        """

    async def close_quietly(self) -> None:
        """Close without masking shutdown errors."""
        try:
            await self.close()
        except Exception:  # pragma: no cover - defensive shutdown path
            pass


def _normalize_uuid(value: str | uuid.UUID | None) -> str:
    if value is None:
        return ""
    return str(value)


class InMemoryEventBus(EventBus):
    """Process-local bus with per-engagement replay buffers."""

    def __init__(self, *, max_events: int = 2000) -> None:
        self._max_events = max(1, int(max_events))
        self._seq = 0
        self._buffers: dict[str, deque[Event]] = {}
        self._all: deque[Event] = deque(maxlen=self._max_events)
        self._condition = asyncio.Condition()

    @property
    def last_sequence(self) -> int:
        return self._seq

    async def start(self) -> None:
        return None

    async def close(self) -> None:
        return None

    async def publish(
        self,
        engagement_id: str | uuid.UUID | None,
        event_type: str,
        data: dict[str, Any],
        *,
        workspace_id: str | uuid.UUID | None = None,
    ) -> str:
        target = _normalize_uuid(engagement_id)
        if not target:
            return ""
        async with self._condition:
            self._seq += 1
            event_id = str(self._seq)
            event = Event(
                id=event_id,
                type=event_type,
                engagement_id=target,
                timestamp=utc_now_iso(),
                data=data,
                workspace_id=_normalize_uuid(workspace_id) or None,
            )
            buffer = self._buffers.get(target)
            if buffer is None:
                buffer = deque(maxlen=self._max_events)
                self._buffers[target] = buffer
            buffer.append(event)
            self._all.append(event)
            self._condition.notify_all()
        return event_id

    def buffered(self, engagement_id: str) -> list[Event]:
        """Return a snapshot of buffered events (for diagnostics/tests)."""
        return list(self._buffers.get(engagement_id, ()))

    @staticmethod
    def _parse_cursor(last_event_id: str | None) -> int:
        if not last_event_id:
            return 0
        try:
            return int(str(last_event_id).strip())
        except ValueError:
            return 0

    async def subscribe(
        self, engagement_id: str, last_event_id: str | None = None
    ) -> AsyncIterator[Event]:
        cursor = self._parse_cursor(last_event_id)
        target = str(engagement_id)
        while True:
            async with self._condition:
                events = [
                    event
                    for event in self._buffers.get(target, ())
                    if int(event.id) > cursor
                ]
                if not events:
                    await self._condition.wait()
                    events = [
                        event
                        for event in self._buffers.get(target, ())
                        if int(event.id) > cursor
                    ]
            for event in events:
                cursor = max(cursor, int(event.id))
                yield event


    def _all_cursor(self, last_event_id: str | None, replay: bool) -> int:
        if last_event_id:
            parsed = self._parse_cursor(last_event_id)
            if parsed > 0:
                return parsed
        return 0 if replay else self._seq

    def subscribe_all(
        self, last_event_id: str | None = None, *, replay: bool = False
    ) -> AsyncIterator[Event]:
        # Capture the cursor eagerly so events published between creating the
        # iterator and the first iteration are not missed in live mode.
        return self._iter_all(self._all_cursor(last_event_id, replay))

    async def _iter_all(self, cursor: int) -> AsyncIterator[Event]:
        while True:
            async with self._condition:
                events = [event for event in self._all if int(event.id) > cursor]
                if not events:
                    await self._condition.wait()
                    events = [event for event in self._all if int(event.id) > cursor]
            for event in events:
                cursor = max(cursor, int(event.id))
                yield event
