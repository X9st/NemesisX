"""NATS JetStream backed event bus (durable per-engagement event stream)."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import uuid
from collections.abc import AsyncIterator
from typing import Any

import nats
import nats.errors
from nats.js.api import (
    AckPolicy,
    ConsumerConfig,
    DeliverPolicy,
    ReplayPolicy,
    RetentionPolicy,
    StorageType,
)
from nats.js.errors import NotFoundError as JsNotFoundError

from app.events.bus import EventBus, _normalize_uuid
from app.events.types import Event, utc_now_iso

logger = logging.getLogger(__name__)


class NatsEventBus(EventBus):
    """Publishes events to ``<prefix>.<engagement_id>`` on JetStream.

    The SSE ``Last-Event-ID`` is the JetStream stream sequence, so a reconnecting
    client resumes from exactly the next message via ``BY_START_SEQUENCE``.
    """

    def __init__(
        self,
        nats_url: str,
        *,
        stream_name: str = "NEMESISX_EVENTS",
        subject_prefix: str = "nemesisx.events",
        connect_timeout: float = 2.0,
        max_reconnect_attempts: int = -1,
    ) -> None:
        self._nats_url = nats_url
        self._stream_name = stream_name
        self._subject_prefix = subject_prefix.strip(".")
        self._connect_timeout = connect_timeout
        self._max_reconnect_attempts = max_reconnect_attempts
        self._nc: Any = None
        self._js: Any = None

    @staticmethod
    async def _on_client_error(exc: Exception) -> None:
        logger.debug("NATS client error: %s", exc)

    @property
    def connected(self) -> bool:
        return bool(self._nc is not None and self._nc.is_connected)

    def subject_for(self, engagement_id: str) -> str:
        return f"{self._subject_prefix}.{engagement_id}"

    async def start(self) -> None:
        if self._nc is not None:
            return
        # Fail fast on the initial handshake (bounded attempts), then enable
        # background reconnects once the connection is established.
        self._nc = await nats.connect(
            servers=[self._nats_url],
            connect_timeout=self._connect_timeout,
            allow_reconnect=False,
            max_reconnect_attempts=1,
            reconnect_time_wait=0.2,
            error_cb=self._on_client_error,
            name="nemesisx-control-plane",
        )
        self._nc.options["allow_reconnect"] = True
        self._nc.options["max_reconnect_attempts"] = self._max_reconnect_attempts
        self._js = self._nc.jetstream()
        await self._ensure_stream()

    async def _ensure_stream(self) -> None:
        assert self._js is not None
        try:
            await self._js.stream_info(self._stream_name)
            return
        except JsNotFoundError:
            pass
        except Exception as exc:  # pragma: no cover - older server error shape
            if "not found" not in str(exc).lower():
                raise
        try:
            await self._js.add_stream(
                name=self._stream_name,
                subjects=[f"{self._subject_prefix}.>"],
                retention=RetentionPolicy.LIMITS,
                storage=StorageType.FILE,
                max_msgs=1_000_000,
                duplicate_window=2,
            )
            logger.info("created NATS JetStream stream %s", self._stream_name)
        except Exception as exc:
            # Another replica may have created the stream concurrently.
            if "already" not in str(exc).lower() and "exists" not in str(exc).lower():
                raise

    async def close(self) -> None:
        nc = self._nc
        self._nc = None
        self._js = None
        if nc is not None:
            with contextlib.suppress(Exception):
                await nc.drain()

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
        js = self._js
        if js is None:
            logger.warning("NATS event bus is not started; dropping %s event", event_type)
            return ""
        event = Event(
            id="",
            type=event_type,
            engagement_id=target,
            timestamp=utc_now_iso(),
            data=data,
            workspace_id=_normalize_uuid(workspace_id) or None,
        )
        try:
            ack = await js.publish(self.subject_for(target), event.to_bytes())
        except Exception as exc:  # pragma: no cover - transient broker failures
            logger.warning("failed to publish %s event to NATS: %s", event_type, exc)
            return ""
        return str(ack.seq)

    @staticmethod
    def _deliver_config(last_event_id: str | None) -> ConsumerConfig:
        config = ConsumerConfig(
            deliver_policy=DeliverPolicy.ALL,
            ack_policy=AckPolicy.EXPLICIT,
            replay_policy=ReplayPolicy.INSTANT,
        )
        if last_event_id and str(last_event_id).strip().isdigit():
            config.deliver_policy = DeliverPolicy.BY_START_SEQUENCE
            config.opt_start_seq = int(str(last_event_id).strip()) + 1
        return config

    async def _iter_subscription(
        self, subject: str, config: ConsumerConfig
    ) -> AsyncIterator[Event]:
        js = self._js
        if js is None:
            return
        config.filter_subject = subject
        try:
            psub = await js.pull_subscribe(subject, stream=self._stream_name, config=config)
        except Exception as exc:  # pragma: no cover - broker failures
            logger.warning("failed to subscribe to %s: %s", subject, exc)
            return
        try:
            while True:
                try:
                    messages = await psub.fetch(batch=20, timeout=1.0)
                except (TimeoutError, nats.errors.TimeoutError):
                    continue
                except asyncio.CancelledError:
                    raise
                except Exception as exc:  # pragma: no cover - reconnect windows
                    logger.info("NATS fetch interrupted for %s: %s", subject, exc)
                    await asyncio.sleep(0.2)
                    continue
                for message in messages:
                    with contextlib.suppress(Exception):
                        await message.ack()
                    metadata = getattr(message, "metadata", None)
                    sequence = getattr(metadata, "sequence", None)
                    stream_seq = int(getattr(sequence, "stream", 0)) if sequence else 0
                    try:
                        event = Event.from_bytes(message.data, event_id=str(stream_seq))
                    except (ValueError, UnicodeDecodeError):
                        continue
                    yield event
        finally:
            with contextlib.suppress(Exception):
                await psub.unsubscribe()

    async def subscribe(
        self, engagement_id: str, last_event_id: str | None = None
    ) -> AsyncIterator[Event]:
        config = self._deliver_config(last_event_id)
        async for event in self._iter_subscription(
            self.subject_for(str(engagement_id)), config
        ):
            yield event

    def subscribe_all(
        self, last_event_id: str | None = None, *, replay: bool = False
    ) -> AsyncIterator[Event]:
        config = ConsumerConfig(
            deliver_policy=DeliverPolicy.NEW,
            ack_policy=AckPolicy.EXPLICIT,
            replay_policy=ReplayPolicy.INSTANT,
        )
        if last_event_id and str(last_event_id).strip().isdigit():
            config.deliver_policy = DeliverPolicy.BY_START_SEQUENCE
            config.opt_start_seq = int(str(last_event_id).strip()) + 1
        elif replay:
            config.deliver_policy = DeliverPolicy.ALL
        return self._iter_subscription(f"{self._subject_prefix}.>", config)
