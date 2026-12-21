"""Fork (session time-travel) and side-question operations."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError, UnprocessableError
from app.core.ids import uuid7
from app.domain.enums import CheckpointNodeType
from app.domain.models.engagement import (
    CheckpointNode,
    Engagement,
    EngagementAttachment,
    SideQuestion,
)
from app.engine.roles import SideQuestionRole
from app.engine.state import (
    MAX_WORKING_MEMORY_CHARS,
    CheckpointStateSnapshot,
    apply_resume_context,
)

# Per-file excerpt budget when embedding attachment text into working memory.
ATTACHMENT_MEMORY_EXCERPT_CHARS = 2000


def attachment_payload_items(
    attachments: Sequence[EngagementAttachment] | None,
) -> list[dict[str, Any]]:
    """Serialize attachment metadata frozen into a checkpoint payload."""
    return [
        {
            "id": str(item.id),
            "filename": item.filename,
            "content_type": item.content_type,
            "size_bytes": item.size_bytes,
            "sha256": item.sha256,
            "object_key": item.object_key,
            "text_excerpt": item.text_excerpt,
        }
        for item in (attachments or ())
    ]


def _attachment_memory_block(attachments: Sequence[EngagementAttachment] | None) -> str:
    items = list(attachments or ())
    if not items:
        return ""
    lines = ["[ATTACHMENTS] 操作员随指令上传的附件（可直接用于定位目标与构造验证请求）："]
    for item in items:
        lines.append(f"### {item.filename} (object_key: {item.object_key})")
        if item.text_excerpt:
            excerpt = item.text_excerpt[:ATTACHMENT_MEMORY_EXCERPT_CHARS]
            if len(item.text_excerpt) > len(excerpt):
                excerpt = f"{excerpt}\n...(内容已截断)"
            lines.append(excerpt)
    lines.append("[/ATTACHMENTS]")
    return "\n".join(lines)


def append_attachment_memory(
    snapshot: CheckpointStateSnapshot, attachments: Sequence[EngagementAttachment] | None
) -> None:
    """Append the [ATTACHMENTS] block so the Agent prompt and forks see it."""
    block = _attachment_memory_block(attachments)
    if not block:
        return
    combined = f"{snapshot.working_memory_summary}\n{block}".strip()
    snapshot.working_memory_summary = combined[-MAX_WORKING_MEMORY_CHARS:]


def snapshot_from_node(node: CheckpointNode | None) -> CheckpointStateSnapshot:
    """Deserialize checkpoint state with a safe fallback to an empty snapshot."""
    if node is None:
        return CheckpointStateSnapshot()
    try:
        return CheckpointStateSnapshot.model_validate(node.state_snapshot or {})
    except Exception:
        return CheckpointStateSnapshot()


async def get_checkpoint(
    session: AsyncSession, engagement_id: uuid.UUID, checkpoint_id: uuid.UUID
) -> CheckpointNode:
    node = await session.get(CheckpointNode, checkpoint_id)
    if node is None or node.engagement_id != engagement_id:
        raise NotFoundError("Checkpoint not found")
    return node


async def create_fork_checkpoint(
    session: AsyncSession,
    *,
    engagement: Engagement,
    checkpoint_id: uuid.UUID,
    branch_name: str | None = None,
    instruction_override: str | None = None,
    injected_headers: dict[str, str] | None = None,
    attachments: Sequence[EngagementAttachment] | None = None,
) -> CheckpointNode:
    """Create a HUMAN_INTERVENTION node forking from an existing checkpoint."""
    parent = await get_checkpoint(session, engagement.id, checkpoint_id)
    resolved_branch = (branch_name or "").strip() or f"branch-{uuid7().hex[:6]}"
    existing = await session.scalar(
        select(CheckpointNode.id)
        .where(
            CheckpointNode.engagement_id == engagement.id,
            CheckpointNode.branch_name == resolved_branch,
        )
        .limit(1)
    )
    if existing is not None:
        raise ConflictError(f"Branch {resolved_branch!r} already exists in this engagement")

    snapshot = snapshot_from_node(parent)
    merged_headers: dict[str, str] = {}
    for raw_key, raw_value in (injected_headers or {}).items():
        key = str(raw_key).strip()
        value = str(raw_value)
        if not key:
            continue
        if "\r" in key or "\n" in key or "\r" in value or "\n" in value:
            raise UnprocessableError("Injected headers must not contain CR/LF characters")
        merged_headers[key] = value
    snapshot.auth_context.update(merged_headers)

    instruction = (instruction_override or "").strip()
    if instruction:
        note = f"[HUMAN_INTERVENTION {resolved_branch}] {instruction}"
        snapshot.working_memory_summary = f"{snapshot.working_memory_summary}\n{note}".strip()[
            -MAX_WORKING_MEMORY_CHARS:
        ]
    apply_resume_context(snapshot)
    append_attachment_memory(snapshot, attachments)
    snapshot.schema_version = "1.0"

    node = CheckpointNode(
        engagement_id=engagement.id,
        parent_id=parent.id,
        branch_name=resolved_branch,
        node_type=CheckpointNodeType.HUMAN_INTERVENTION,
        state_snapshot=snapshot.model_dump(mode="json"),
        payload={
            "instruction_override": instruction,
            "injected_header_keys": sorted(merged_headers),
            "source_checkpoint_id": str(parent.id),
            "attachments": attachment_payload_items(attachments),
        },
    )
    session.add(node)
    await session.flush()
    return node


async def create_side_question(
    session: AsyncSession,
    *,
    engagement: Engagement,
    question: str,
    asked_by_user_id: uuid.UUID,
    side_role: SideQuestionRole,
    checkpoint_id: uuid.UUID | None = None,
) -> tuple[SideQuestion, CheckpointNode | None]:
    """Answer a read-only side question without touching the main DAG."""
    checkpoint: CheckpointNode | None
    if checkpoint_id is not None:
        checkpoint = await get_checkpoint(session, engagement.id, checkpoint_id)
    else:
        checkpoint = await session.scalar(
            select(CheckpointNode)
            .where(CheckpointNode.engagement_id == engagement.id)
            .order_by(CheckpointNode.created_at.desc(), CheckpointNode.id.desc())
            .limit(1)
        )
    snapshot = snapshot_from_node(checkpoint)
    response = await side_role.answer(
        question=question,
        snapshot=snapshot,
        engagement_id=engagement.id,
        workspace_id=engagement.workspace_id,
        checkpoint_node_id=checkpoint.id if checkpoint is not None else None,
        branch_name=checkpoint.branch_name if checkpoint is not None else "main",
    )
    llm_call_id: uuid.UUID | None = None
    if response.invocation_log_ids:
        try:
            llm_call_id = uuid.UUID(response.invocation_log_ids[0])
        except ValueError:
            llm_call_id = None
    row = SideQuestion(
        workspace_id=engagement.workspace_id,
        engagement_id=engagement.id,
        checkpoint_node_id=checkpoint.id if checkpoint is not None else None,
        asked_by_user_id=asked_by_user_id,
        question_md=question.strip(),
        answer_md=response.content.strip(),
        llm_call_id=llm_call_id,
    )
    session.add(row)
    await session.flush()
    return row, checkpoint

async def create_inline_intervention_checkpoint(
    session: AsyncSession,
    *,
    engagement: Engagement,
    instruction: str,
    branch_name: str = "main",
    attachments: Sequence[EngagementAttachment] | None = None,
) -> CheckpointNode:
    """Append a HUMAN_INTERVENTION node on an existing branch (or create its root)."""
    resolved_branch = (branch_name or "").strip() or "main"
    parent = await session.scalar(
        select(CheckpointNode)
        .where(
            CheckpointNode.engagement_id == engagement.id,
            CheckpointNode.branch_name == resolved_branch,
        )
        .order_by(CheckpointNode.created_at.desc(), CheckpointNode.id.desc())
        .limit(1)
    )
    if parent is not None:
        snapshot = snapshot_from_node(parent)
    else:
        snapshot = CheckpointStateSnapshot(
            active_goals=[engagement.description or f"Assess {engagement.name}"],
            working_memory_summary=f"Engagement {engagement.name} initialized",
        )
    resolved_instruction = (instruction or "").strip()
    if resolved_instruction:
        note = f"[HUMAN_INTERVENTION {resolved_branch}] {resolved_instruction}"
        snapshot.working_memory_summary = (
            f"{snapshot.working_memory_summary}\n{note}".strip()[-MAX_WORKING_MEMORY_CHARS:]
        )
    if parent is not None:
        apply_resume_context(snapshot)
    append_attachment_memory(snapshot, attachments)
    snapshot.schema_version = "1.0"
    node = CheckpointNode(
        engagement_id=engagement.id,
        parent_id=parent.id if parent is not None else None,
        branch_name=resolved_branch,
        node_type=CheckpointNodeType.HUMAN_INTERVENTION,
        state_snapshot=snapshot.model_dump(mode="json"),
        payload={
            "instruction_override": resolved_instruction,
            "injected_header_keys": [],
            "source_checkpoint_id": str(parent.id) if parent is not None else None,
            "attachments": attachment_payload_items(attachments),
        },
    )
    session.add(node)
    await session.flush()
    return node

