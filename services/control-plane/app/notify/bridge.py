"""Event-bus subscriber that fans alarm events out to notification channels.

Listens for ``finding.discovered`` / ``finding.confirmed`` / ``gateway.alert``
(WAF detection or circuit breaker / target degraded alerts) and delivers them
asynchronously through the workspace's enabled notification channels and rules.
Delivery failures are logged and never propagate back into the event loop.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import uuid
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass
from typing import Any, Protocol

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.domain.enums import Severity
from app.domain.models.engagement import Engagement
from app.events import (
    EVENT_FINDING_CONFIRMED,
    EVENT_FINDING_DISCOVERED,
    EVENT_GATEWAY_ALERT,
    Event,
    EventBus,
)
from app.notify.providers import DeliveryResult, NotificationDispatcher

logger = logging.getLogger(__name__)

AUTO_NOTIFY_EVENT_TYPES: frozenset[str] = frozenset(
    {EVENT_FINDING_DISCOVERED, EVENT_FINDING_CONFIRMED, EVENT_GATEWAY_ALERT}
)


class WorkspaceEventDispatcher(Protocol):
    """Subset of NotificationDispatcher used by the bridge (test seam)."""

    async def dispatch_workspace_event(
        self,
        session: AsyncSession,
        *,
        workspace_id: uuid.UUID,
        event_type: str,
        severity: Severity | None,
        title: str,
        body: str,
        payload: Mapping[str, Any] | None = None,
    ) -> list[DeliveryResult]: ...


@dataclass(frozen=True, slots=True)
class NotificationMessage:
    """Human-readable notification derived from one bus event."""

    title: str
    body: str
    severity: Severity | None
    payload: dict[str, Any]


def _text(value: Any, default: str = "") -> str:
    if isinstance(value, str):
        cleaned = value.strip()
        return cleaned if cleaned else default
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    return default


def _parse_severity(value: Any) -> Severity:
    if isinstance(value, str):
        try:
            return Severity(value.strip().upper())
        except ValueError:
            return Severity.MEDIUM
    return Severity.MEDIUM


def _finding_message(event: Event) -> NotificationMessage:
    data = event.data
    title = _text(data.get("title"), "未命名漏洞")[:300]
    vuln_class = _text(data.get("vuln_class"), "UNCLASSIFIED")[:80]
    severity = _parse_severity(data.get("severity"))
    status = _text(data.get("status"), "UNKNOWN")[:40]
    finding_id = _text(data.get("finding_id"), "unknown")
    engagement_id = event.engagement_id
    if event.type == EVENT_FINDING_DISCOVERED:
        message_title = f"[新漏洞发现] {title}"
        body = (
            f"漏洞类: {vuln_class}\n"
            f"严重度: {severity.value}\n"
            f"状态: {status}\n"
            f"战役: {engagement_id}\n"
            f"漏洞 ID: {finding_id}"
        )
    else:
        message_title = f"[漏洞已确认] {title}"
        body = (
            f"漏洞类: {vuln_class}\n"
            f"严重度: {severity.value}\n"
            f"战役: {engagement_id}\n"
            f"漏洞 ID: {finding_id}\n"
            "已触发 0-Token 剧本编译与经验记忆提炼。"
        )
    payload = dict(data)
    payload.update({"event_id": event.id, "engagement_id": engagement_id})
    return NotificationMessage(
        title=message_title[:200],
        body=body[:3500],
        severity=severity,
        payload=payload,
    )


def _gateway_alert_message(event: Event) -> NotificationMessage | None:
    data = event.data
    raw_type = _text(data.get("alert_type")).upper()
    if "WAF" in raw_type:
        title = "网关 WAF 告警"
    elif "DEGRADED" in raw_type or "CIRCUIT" in raw_type:
        title = "网关熔断告警"
    else:
        # OUT_OF_SCOPE / READ_ONLY_BLOCKED noise is not broadcast.
        return None
    host = _text(data.get("host"), "unknown")[:255]
    detail = _text(data.get("detail"))[:500]
    metric = data.get("metric_value")
    metric_text = f"{metric}" if isinstance(metric, (int, float)) else "n/a"
    runner_id = _text(data.get("runner_id"), "unknown")
    engagement_id = event.engagement_id
    body = (
        f"告警类型: {raw_type or 'UNKNOWN'}\n"
        f"目标主机: {host}\n"
        f"指标值: {metric_text}\n"
        f"战役: {engagement_id}\n"
        f"节点: {runner_id}"
    )
    if detail:
        body = f"{body}\n详情: {detail}"
    payload = dict(data)
    payload.update({"event_id": event.id, "engagement_id": engagement_id})
    return NotificationMessage(
        title=title,
        body=body[:3500],
        severity=Severity.HIGH,
        payload=payload,
    )


def build_notification(event: Event) -> NotificationMessage | None:
    """Translate a bus event into a notification, or None when not eligible."""
    if event.type in (EVENT_FINDING_DISCOVERED, EVENT_FINDING_CONFIRMED):
        return _finding_message(event)
    if event.type == EVENT_GATEWAY_ALERT:
        return _gateway_alert_message(event)
    return None


def _parse_uuid(value: str | None) -> uuid.UUID | None:
    if not value:
        return None
    try:
        return uuid.UUID(str(value))
    except (ValueError, AttributeError, TypeError):
        return None


class NotificationBridge:
    """Background consumer bridging the event bus to notification delivery."""

    def __init__(
        self,
        bus: EventBus,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        dispatcher: WorkspaceEventDispatcher | None = None,
        timeout: float = 10.0,
    ) -> None:
        self._bus = bus
        self._session_factory = session_factory
        self._dispatcher: WorkspaceEventDispatcher = dispatcher or NotificationDispatcher(
            timeout=timeout
        )
        self._task: asyncio.Task[None] | None = None
        self._handled = 0

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    @property
    def handled_count(self) -> int:
        return self._handled

    async def start(self) -> None:
        if self.running:
            return
        # Create the subscription eagerly so events published right after
        # start() are never missed by the in-memory live cursor.
        iterator = self._bus.subscribe_all()
        self._task = asyncio.create_task(
            self._run(iterator), name="nemesisx-notification-bridge"
        )

    async def stop(self) -> None:
        task = self._task
        self._task = None
        if task is None:
            return
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await task

    async def _run(self, iterator: AsyncIterator[Event]) -> None:
        try:
            async for event in iterator:
                try:
                    await self.handle_event(event)
                except asyncio.CancelledError:
                    raise
                except Exception:  # pragma: no cover - defensive loop guard
                    logger.warning(
                        "notification bridge failed on %s", event.type, exc_info=True
                    )
        except asyncio.CancelledError:
            raise
        except Exception:  # pragma: no cover - defensive loop guard
            logger.exception("notification bridge stopped unexpectedly")

    @staticmethod
    async def _resolve_workspace_id(
        session: AsyncSession, engagement_id: str
    ) -> uuid.UUID | None:
        engagement_uuid = _parse_uuid(engagement_id)
        if engagement_uuid is None:
            return None
        workspace_id: uuid.UUID | None = await session.scalar(
            select(Engagement.workspace_id).where(
                Engagement.id == engagement_uuid, Engagement.deleted_at.is_(None)
            )
        )
        return workspace_id

    async def handle_event(self, event: Event) -> list[DeliveryResult]:
        """Process one event; returns the delivery results (empty when ignored)."""
        message = build_notification(event)
        if message is None:
            return []
        workspace_id = _parse_uuid(event.workspace_id)
        async with self._session_factory() as session:
            if workspace_id is None:
                workspace_id = await self._resolve_workspace_id(session, event.engagement_id)
            if workspace_id is None:
                logger.debug(
                    "dropping %s notification: unknown workspace for engagement %s",
                    event.type,
                    event.engagement_id,
                )
                return []
            try:
                results = await self._dispatcher.dispatch_workspace_event(
                    session,
                    workspace_id=workspace_id,
                    event_type=event.type,
                    severity=message.severity,
                    title=message.title,
                    body=message.body,
                    payload=message.payload,
                )
            except Exception:  # pragma: no cover - dispatcher should not raise
                logger.warning(
                    "notification dispatch failed for %s", event.type, exc_info=True
                )
                return []
            self._handled += 1
            return list(results)
