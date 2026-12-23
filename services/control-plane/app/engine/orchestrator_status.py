"""Status transition helpers for branch finalization."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import EngagementStatus
from app.domain.models.engagement import Engagement

_LOCKED_STATUSES = frozenset(
    {
        EngagementStatus.ARCHIVED,
        EngagementStatus.CANCELLED,
        EngagementStatus.FAILED,
    }
)


async def finalize_branch_status(
    session: AsyncSession,
    engagement: Engagement,
    *,
    branch_name: str,
    has_pending: bool,
) -> None:
    """Persist the post-branch status without overwriting concurrent terminal states."""
    await session.refresh(engagement, attribute_names=["status", "terminal_reason"])
    if engagement.status not in _LOCKED_STATUSES:
        if branch_name != "main" or has_pending:
            engagement.status = EngagementStatus.RUNNING
        else:
            engagement.status = EngagementStatus.COMPLETED
        engagement.terminal_reason = None
    await session.commit()
