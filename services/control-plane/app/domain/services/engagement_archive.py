"""Archive / unarchive lifecycle helpers for engagements."""

from __future__ import annotations

from app.core.errors import ConflictError
from app.domain.enums import EngagementStatus
from app.domain.models.engagement import Engagement

_ACTIVE_STATUSES = frozenset(
    {
        EngagementStatus.QUEUED,
        EngagementStatus.RUNNING,
        EngagementStatus.PAUSED,
        EngagementStatus.DEGRADED,
    }
)


def apply_archive_action(engagement: Engagement, action: str) -> None:
    """Apply ``archive`` / ``unarchive`` while preserving the previous status."""
    if action == "archive":
        if engagement.status is EngagementStatus.ARCHIVED:
            return
        if engagement.status in _ACTIVE_STATUSES:
            raise ConflictError("任务正在运行或处于活动状态，请先停止或取消任务后再归档")
        engagement.archived_from_status = engagement.status.value
        engagement.status = EngagementStatus.ARCHIVED
        return
    if action == "unarchive":
        if engagement.status is not EngagementStatus.ARCHIVED:
            raise ConflictError("任务尚未归档，无需取消归档")
        try:
            restored = EngagementStatus(engagement.archived_from_status or "")
        except ValueError:
            restored = EngagementStatus.COMPLETED
        if restored is EngagementStatus.ARCHIVED:
            restored = EngagementStatus.COMPLETED
        engagement.status = restored
        engagement.archived_from_status = None
        return
    raise ConflictError(f"Unsupported archive action {action!r}")
