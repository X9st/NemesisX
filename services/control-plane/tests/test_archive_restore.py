"""Tests for .nmx archive restore (cross-workspace import)."""

from __future__ import annotations

import json
import uuid
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.archive import (
    ArchiveError,
    build_engagement_archive,
    restore_engagement_archive,
)
from app.core.ids import uuid7
from app.domain.enums import (
    AssetType,
    EngagementStatus,
    EvidenceCapsuleType,
    FindingStatus,
    OperationMode,
    PlaybookFormat,
    RetestExecutionMode,
    RetestResult,
    Severity,
)
from app.domain.models.asset import Asset
from app.domain.models.engagement import CheckpointNode, Engagement, SideQuestion
from app.domain.models.finding import EvidenceCapsule, Finding, Playbook, RetestRun
from app.domain.models.identity import Workspace
from app.infra.evidence_store import LocalEvidenceStore
from tests.test_archive import (
    SCRIPT_CONTENT,
    _make_zip,
    _rewrite_zip,
    _seed,
)

# -------------------------------------------------------------------- restore


async def test_restore_into_new_workspace_and_dedupe(
    db_session: AsyncSession, tmp_path: Path
) -> None:
    seeded = await _seed(db_session, tmp_path)
    store = LocalEvidenceStore(str(tmp_path / "evidence"))
    bundle = await build_engagement_archive(
        db_session,
        engagement=seeded.engagement,
        workspace=seeded.workspace,
        evidence_store=store,
    )
    target = Workspace(
        id=uuid7(),
        slug=f"target-{uuid.uuid4().hex[:8]}",
        name="Target Workspace",
    )
    db_session.add(target)
    await db_session.flush()

    result = await restore_engagement_archive(
        db_session, workspace=target, content=bundle.content
    )
    assert result.engagement_id != seeded.engagement.id
    assert result.name == "Q4 External Red Team (restored)"
    assert (
        result.assets,
        result.checkpoints,
        result.findings,
        result.evidence_capsules,
        result.playbooks,
        result.side_questions,
        result.retests,
        result.blobs,
    ) == (1, 2, 1, 1, 1, 1, 1, 1)

    restored_engagement = await db_session.scalar(
        select(Engagement).where(Engagement.id == result.engagement_id)
    )
    assert restored_engagement is not None
    assert restored_engagement.id != seeded.engagement.id
    assert restored_engagement.workspace_id == target.id
    assert restored_engagement.status == EngagementStatus.DRAFT
    assert restored_engagement.operation_mode == OperationMode.ACTIVE_VERIFY
    assert restored_engagement.runner_selector == {"labels": {"env": "lab"}}
    assert restored_engagement.safety_policy == {"max_rps": 5}
    assert restored_engagement.token_usage["total_tokens"] == 123
    assert restored_engagement.terminal_reason is None

    checkpoints = list(
        (
            await db_session.scalars(
                select(CheckpointNode).where(
                    CheckpointNode.engagement_id == restored_engagement.id
                )
            )
        ).all()
    )
    assert len(checkpoints) == 2
    root = next(cp for cp in checkpoints if cp.payload.get("step") == 1)
    child = next(cp for cp in checkpoints if cp.payload.get("tool") == "http")
    assert root.id != seeded.checkpoint_ids[0]
    assert child.id != seeded.checkpoint_ids[1]
    assert root.parent_id is None
    assert child.parent_id == root.id
    assert child.state_snapshot["headers"]["Authorization"] == "[REDACTED]"
    assert child.state_snapshot["headers"]["X-Trace"] == "ok"

    findings = list(
        (
            await db_session.scalars(
                select(Finding).where(Finding.workspace_id == target.id)
            )
        ).all()
    )
    assert len(findings) == 1
    finding = findings[0]
    assert finding.engagement_id == restored_engagement.id
    assert finding.fingerprint == "fp-sqli-login-001"
    assert finding.status == FindingStatus.CONFIRMED
    assert finding.severity == Severity.HIGH
    assert finding.cvss_score == pytest.approx(8.1)
    assert finding.code_location == {"file": "app/login.py", "line": 42}
    assert finding.checkpoint_node_id == child.id

    asset = await db_session.scalar(
        select(Asset).where(Asset.id == finding.asset_id)
    )
    assert asset is not None
    assert asset.id != seeded.asset_id
    assert asset.workspace_id == target.id
    assert asset.identifier == "https://portal.example.com"
    assert asset.asset_type == AssetType.WEB_APP
    assert asset.custom_attrs["api_key"] == "[REDACTED]"
    assert asset.custom_attrs["owner"] == "blue-team"
    assert asset.tech_stack == ["nginx", "react"]
    assert asset.tags == ["external", "web"]
    assert asset.port == 443
    assert asset.risk_score == pytest.approx(7.5)

    capsules = list(
        (
            await db_session.scalars(
                select(EvidenceCapsule).where(
                    EvidenceCapsule.finding_id == finding.id
                )
            )
        ).all()
    )
    assert len(capsules) == 1
    capsule = capsules[0]
    assert capsule.id != seeded.capsule_id
    assert capsule.capsule_type == EvidenceCapsuleType.HTTP_TRAFFIC
    assert capsule.summary_meta["request"]["headers"]["Authorization"] == "[REDACTED]"
    assert capsule.summary_meta["request"]["headers"]["X-Trace"] == "ok"
    assert capsule.summary_meta["variables"]["password"] == "[REDACTED]"
    assert capsule.summary_meta["variables"]["username"] == "admin"
    assert capsule.s3_object_key.endswith(".gz")

    playbooks = list(
        (
            await db_session.scalars(
                select(Playbook).where(Playbook.finding_id == finding.id)
            )
        ).all()
    )
    assert len(playbooks) == 1
    playbook = playbooks[0]
    assert playbook.id != seeded.playbook_id
    assert playbook.workspace_id == target.id
    assert playbook.format == PlaybookFormat.NEMESIS_YAML
    assert playbook.version == 2
    assert playbook.script_content == SCRIPT_CONTENT
    assert playbook.is_verified is False
    assert playbook.last_run_status is None

    runs = list(
        (
            await db_session.scalars(
                select(RetestRun).where(RetestRun.finding_id == finding.id)
            )
        ).all()
    )
    assert len(runs) == 1
    run = runs[0]
    assert run.playbook_id == playbook.id
    assert run.evidence_capsule_id == capsule.id
    assert run.execution_mode == RetestExecutionMode.DETERMINISTIC_PLAYBOOK
    assert run.result == RetestResult.STILL_VULNERABLE
    assert run.token_cost == 0
    assert run.triggered_by_user_id is None

    questions = list(
        (
            await db_session.scalars(
                select(SideQuestion).where(
                    SideQuestion.engagement_id == restored_engagement.id
                )
            )
        ).all()
    )
    assert len(questions) == 1
    assert questions[0].checkpoint_node_id == child.id
    assert questions[0].question_md == "What is the WAF?"
    assert questions[0].answer_md == "See **WAF** note."

    # Restoring the same archive again creates a new engagement, dedupes the
    # finding by fingerprint and does not duplicate the playbook or asset.
    second = await restore_engagement_archive(
        db_session, workspace=target, content=bundle.content
    )
    assert second.engagement_id != result.engagement_id
    finding_count = await db_session.scalar(
        select(func.count())
        .select_from(Finding)
        .where(Finding.workspace_id == target.id)
    )
    assert finding_count == 1
    playbook_count = await db_session.scalar(
        select(func.count())
        .select_from(Playbook)
        .where(Playbook.finding_id == finding.id)
    )
    assert playbook_count == 1
    asset_count = await db_session.scalar(
        select(func.count()).select_from(Asset).where(Asset.workspace_id == target.id)
    )
    assert asset_count == 1
    still_one = await db_session.scalar(
        select(Finding).where(Finding.workspace_id == target.id)
    )
    assert still_one is not None
    assert still_one.id == finding.id


# ---------------------------------------------------------------- error paths


async def test_restore_rejects_garbage_and_bad_format(
    db_session: AsyncSession,
) -> None:
    workspace = Workspace(
        id=uuid7(),
        slug=f"err-{uuid.uuid4().hex[:8]}",
        name="Error Workspace",
    )
    db_session.add(workspace)
    await db_session.flush()

    with pytest.raises(ArchiveError):
        await restore_engagement_archive(
            db_session, workspace=workspace, content=b"not a zip at all"
        )
    with pytest.raises(ArchiveError):
        await restore_engagement_archive(
            db_session, workspace=workspace, content=b""
        )

    bad_format = _make_zip(
        {"manifest.json": json.dumps({"format": "other/99", "files": []}).encode()}
    )
    with pytest.raises(ArchiveError):
        await restore_engagement_archive(
            db_session, workspace=workspace, content=bad_format
        )

    missing_manifest = _make_zip({"data/engagement.json": b"{}"})
    with pytest.raises(ArchiveError):
        await restore_engagement_archive(
            db_session, workspace=workspace, content=missing_manifest
        )


async def test_restore_rejects_traversal_tampered_and_missing_entries(
    db_session: AsyncSession, tmp_path: Path
) -> None:
    seeded = await _seed(db_session, tmp_path)
    store = LocalEvidenceStore(str(tmp_path / "evidence"))
    bundle = await build_engagement_archive(
        db_session,
        engagement=seeded.engagement,
        workspace=seeded.workspace,
        evidence_store=store,
    )
    workspace = Workspace(
        id=uuid7(),
        slug=f"err-{uuid.uuid4().hex[:8]}",
        name="Error Workspace 2",
    )
    db_session.add(workspace)
    await db_session.flush()

    traversal = _rewrite_zip(bundle.content, add={"../evil": b"pwned"})
    with pytest.raises(ArchiveError):
        await restore_engagement_archive(
            db_session, workspace=workspace, content=traversal
        )

    tampered = _rewrite_zip(
        bundle.content,
        replace={"data/findings.json": b'[{"tampered": true}]'},
    )
    with pytest.raises(ArchiveError):
        await restore_engagement_archive(
            db_session, workspace=workspace, content=tampered
        )

    missing = _rewrite_zip(bundle.content, drop="data/findings.json")
    with pytest.raises(ArchiveError):
        await restore_engagement_archive(
            db_session, workspace=workspace, content=missing
        )

    extra_unlisted = _rewrite_zip(
        bundle.content, add={f"blobs/{'0' * 64}": b"extra"}
    )
    with pytest.raises(ArchiveError):
        await restore_engagement_archive(
            db_session, workspace=workspace, content=extra_unlisted
        )


async def test_restore_rejects_entry_count_and_size_limits(
    db_session: AsyncSession, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace = Workspace(
        id=uuid7(),
        slug=f"limit-{uuid.uuid4().hex[:8]}",
        name="Limit Workspace",
    )
    db_session.add(workspace)
    await db_session.flush()

    too_many = _make_zip({f"blobs/{index:064x}": b"" for index in range(4001)})
    with pytest.raises(ArchiveError):
        await restore_engagement_archive(
            db_session, workspace=workspace, content=too_many
        )

    seeded = await _seed(db_session, tmp_path)
    store = LocalEvidenceStore(str(tmp_path / "evidence"))
    bundle = await build_engagement_archive(
        db_session,
        engagement=seeded.engagement,
        workspace=seeded.workspace,
        evidence_store=store,
    )
    monkeypatch.setattr("app.archive.restore.MAX_ARCHIVE_UNCOMPRESSED_BYTES", 64)
    with pytest.raises(ArchiveError):
        await restore_engagement_archive(
            db_session, workspace=workspace, content=bundle.content
        )
