"""Tests for sanitized ``.nmx`` archive export and sanitization helpers."""

from __future__ import annotations

import hashlib
import io
import json
import uuid
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.archive import (
    ARCHIVE_FORMAT,
    ArchiveBundle,
    build_engagement_archive,
    sanitize_obj,
)
from app.archive.sanitize import SENSITIVE_KEYS, sanitize_headers
from app.core.ids import uuid7
from app.domain.enums import (
    AssetSource,
    AssetType,
    CheckpointNodeType,
    EngagementStatus,
    EvidenceCapsuleType,
    FindingStatus,
    OperationMode,
    PlaybookFormat,
    RetestExecutionMode,
    RetestResult,
    Severity,
)
from app.domain.models.audit import AuditLog
from app.domain.models.engagement import CheckpointNode, Engagement, SideQuestion
from app.domain.models.finding import EvidenceCapsule, Finding, Playbook, RetestRun
from app.domain.models.identity import Workspace
from app.domain.services.finding_service import upsert_asset
from app.infra.evidence_store import LocalEvidenceStore, evidence_object_key

SCRIPT_CONTENT = "name: sqli-login\nsteps: []\n"
BLOB_BYTES = b"\x1f\x8bcompressed-evidence-payload" + bytes(range(64))
DATA_FILE_NAMES = (
    "data/assets.json",
    "data/audit_logs.json",
    "data/checkpoints.json",
    "data/engagement.json",
    "data/evidence_capsules.json",
    "data/findings.json",
    "data/playbooks.json",
    "data/retest_runs.json",
    "data/side_questions.json",
)


@dataclass(slots=True)
class Seeded:
    workspace: Workspace
    engagement: Engagement
    asset_id: uuid.UUID
    checkpoint_ids: tuple[uuid.UUID, uuid.UUID]
    finding_id: uuid.UUID
    capsule_id: uuid.UUID
    playbook_id: uuid.UUID
    blob: bytes
    blob_sha: str


async def _seed(session: AsyncSession, tmp_path: Path) -> Seeded:
    workspace = Workspace(
        id=uuid7(),
        slug=f"archive-{uuid.uuid4().hex[:8]}",
        name="Archive Workspace",
    )
    session.add(workspace)
    await session.flush()

    engagement = Engagement(
        id=uuid7(),
        workspace_id=workspace.id,
        name="Q4 External Red Team",
        description="Seed engagement for archive tests",
        status=EngagementStatus.QUEUED,
        operation_mode=OperationMode.ACTIVE_VERIFY,
        runner_selector={"labels": {"env": "lab"}},
        safety_policy={"max_rps": 5},
        token_usage={
            "total_tokens": 123,
            "prompt_tokens": 100,
            "completion_tokens": 23,
        },
    )
    session.add(engagement)
    await session.flush()

    asset_id = await upsert_asset(
        session,
        workspace_id=workspace.id,
        asset_type=AssetType.WEB_APP,
        identifier="https://portal.example.com",
        normalized_host="portal.example.com",
        source=AssetSource.MANUAL,
        tech_stack=["nginx", "react"],
        tags=["external", "web"],
        custom_attrs={
            "api_key": "sk-1234567890",
            "owner": "blue-team",
            "note": "Authorization: Bearer assetsecrettoken",
        },
        risk_score=7.5,
        port=443,
    )

    root = CheckpointNode(
        id=uuid7(),
        engagement_id=engagement.id,
        parent_id=None,
        branch_name="main",
        node_type=CheckpointNodeType.PLAN,
        state_snapshot={"goal": "map login"},
        payload={"step": 1},
    )
    child = CheckpointNode(
        id=uuid7(),
        engagement_id=engagement.id,
        parent_id=root.id,
        branch_name="main",
        node_type=CheckpointNodeType.TOOL_CALL,
        state_snapshot={
            "headers": {
                "Authorization": "Bearer super-secret-token",
                "X-Trace": "ok",
            }
        },
        payload={"tool": "http"},
    )
    session.add_all([root, child])
    await session.flush()

    session.add(
        SideQuestion(
            id=uuid7(),
            workspace_id=workspace.id,
            engagement_id=engagement.id,
            checkpoint_node_id=child.id,
            asked_by_user_id=None,
            question_md="What is the WAF?",
            answer_md="See **WAF** note.",
            llm_call_id=None,
        )
    )

    finding = Finding(
        id=uuid7(),
        workspace_id=workspace.id,
        engagement_id=engagement.id,
        asset_id=asset_id,
        checkpoint_node_id=child.id,
        fingerprint="fp-sqli-login-001",
        title="SQL injection in login",
        vuln_class="SQLI",
        severity=Severity.HIGH,
        cvss_score=8.1,
        status=FindingStatus.CONFIRMED,
        description_md="Injection in username field",
        remediation_md="Use parameterized queries",
        code_location={"file": "app/login.py", "line": 42},
    )
    session.add(finding)
    await session.flush()

    capsule_id = uuid7()
    blob_sha = hashlib.sha256(BLOB_BYTES).hexdigest()
    store = LocalEvidenceStore(str(tmp_path / "evidence"))
    object_key = evidence_object_key(str(engagement.id), str(capsule_id))
    await store.put(object_key, BLOB_BYTES, "application/gzip+http", blob_sha)
    capsule = EvidenceCapsule(
        id=capsule_id,
        finding_id=finding.id,
        capsule_type=EvidenceCapsuleType.HTTP_TRAFFIC,
        s3_object_key=object_key,
        sha256_checksum=blob_sha,
        summary_meta={
            "request": {
                "method": "POST",
                "url": "https://portal.example.com/login",
                "headers": {
                    "Authorization": "Bearer super-secret-token",
                    "X-Trace": "ok",
                    "Cookie": "sid=abcdef123456",
                },
            },
            "variables": {"password": "hunter2", "username": "admin"},
            "token_usage": {"total_tokens": 42},
        },
    )
    session.add(capsule)
    await session.flush()

    playbook = Playbook(
        id=uuid7(),
        workspace_id=workspace.id,
        finding_id=finding.id,
        format=PlaybookFormat.NEMESIS_YAML,
        script_content=SCRIPT_CONTENT,
        version=2,
        is_verified=True,
        last_run_status=RetestResult.STILL_VULNERABLE,
    )
    session.add(playbook)
    await session.flush()
    session.add(
        RetestRun(
            id=uuid7(),
            finding_id=finding.id,
            playbook_id=playbook.id,
            execution_mode=RetestExecutionMode.DETERMINISTIC_PLAYBOOK,
            result=RetestResult.STILL_VULNERABLE,
            token_cost=0,
            evidence_capsule_id=capsule_id,
            triggered_by_user_id=None,
        )
    )

    # Seed data that must NOT leak into the archive: an unrelated audit log and
    # a finding belonging to another engagement in the same workspace.
    other_engagement = Engagement(
        id=uuid7(),
        workspace_id=workspace.id,
        name="Other engagement",
        status=EngagementStatus.DRAFT,
        operation_mode=OperationMode.READ_ONLY,
    )
    session.add(other_engagement)
    await session.flush()
    session.add(
        Finding(
            id=uuid7(),
            workspace_id=workspace.id,
            engagement_id=other_engagement.id,
            asset_id=asset_id,
            fingerprint="fp-other-engagement",
            title="Other finding",
            vuln_class="XSS",
            severity=Severity.LOW,
            status=FindingStatus.TRIAGING,
        )
    )
    session.add_all(
        [
            AuditLog(
                id=uuid7(),
                workspace_id=workspace.id,
                actor_user_id=None,
                actor_ip="203.0.113.7",
                action="finding.confirmed",
                resource_type="finding",
                resource_id=str(finding.id),
                before_snapshot={"status": "TRIAGING", "api_key": "secret-abc"},
                after_snapshot={
                    "status": "CONFIRMED",
                    "Authorization": "Bearer topsecretvalue",
                },
            ),
            AuditLog(
                id=uuid7(),
                workspace_id=workspace.id,
                actor_user_id=None,
                actor_ip="203.0.113.7",
                action="engagement.created",
                resource_type="engagement",
                resource_id=str(engagement.id),
                before_snapshot=None,
                after_snapshot={"name": "Q4 External Red Team"},
            ),
            AuditLog(
                id=uuid7(),
                workspace_id=workspace.id,
                actor_user_id=None,
                actor_ip="203.0.113.7",
                action="unrelated.action",
                resource_type="workspace",
                resource_id="unrelated-resource-id",
                before_snapshot=None,
                after_snapshot={"note": "must not be exported"},
            ),
        ]
    )
    await session.flush()
    return Seeded(
        workspace=workspace,
        engagement=engagement,
        asset_id=asset_id,
        checkpoint_ids=(root.id, child.id),
        finding_id=finding.id,
        capsule_id=capsule_id,
        playbook_id=playbook.id,
        blob=BLOB_BYTES,
        blob_sha=blob_sha,
    )


def _make_zip(entries: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, payload in entries.items():
            archive.writestr(name, payload)
    return buffer.getvalue()


def _rewrite_zip(
    content: bytes,
    *,
    replace: dict[str, bytes] | None = None,
    drop: str | None = None,
    add: dict[str, bytes] | None = None,
) -> bytes:
    buffer = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(content)) as source,
        zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as target,
    ):
        for info in source.infolist():
            if info.filename == drop:
                continue
            payload = source.read(info.filename)
            if replace and info.filename in replace:
                payload = replace[info.filename]
            target.writestr(info.filename, payload)
        for name, payload in (add or {}).items():
            target.writestr(name, payload)
    return buffer.getvalue()


# ------------------------------------------------------------------ sanitize


def test_sanitize_obj_and_headers() -> None:
    assert "password" in SENSITIVE_KEYS
    assert "authorization" in SENSITIVE_KEYS
    raw: dict[str, Any] = {
        "request": {
            "headers": {
                "Authorization": "Bearer abcdefgh",
                "X-Trace": "ok",
            }
        },
        "variables": {"password": "hunter2", "username": "admin"},
        "token_usage": {
            "prompt_tokens": 1,
            "completion_tokens": 2,
            "total_tokens": 3,
        },
        "api_key": "sk-1234567890",
        "nested": [{"client_secret": "s3cr3t", "ok": True}],
    }
    cleaned = sanitize_obj(raw)
    assert cleaned["request"]["headers"]["Authorization"] == "[REDACTED]"
    assert cleaned["request"]["headers"]["X-Trace"] == "ok"
    assert cleaned["variables"] == {"password": "[REDACTED]", "username": "admin"}
    assert cleaned["token_usage"] == {
        "prompt_tokens": 1,
        "completion_tokens": 2,
        "total_tokens": 3,
    }
    assert cleaned["api_key"] == "[REDACTED]"
    assert cleaned["nested"][0] == {"client_secret": "[REDACTED]", "ok": True}
    assert raw["api_key"] == "sk-1234567890"

    assert sanitize_headers(
        {
            "Authorization": "Bearer x",
            "Cookie": "sid=1",
            "X-Trace": "Bearer abcdefgh",
        }
    ) == {
        "Authorization": "[REDACTED]",
        "Cookie": "[REDACTED]",
        "X-Trace": "Bearer [REDACTED]",
    }


def test_sanitize_obj_caps_recursion_depth() -> None:
    deep: Any = "leaf"
    for _ in range(40):
        deep = {"child": deep}
    result = sanitize_obj(deep)
    node: Any = result
    depth = 0
    while isinstance(node, dict):
        node = node["child"]
        depth += 1
    assert node == "[MAX_DEPTH]"
    assert depth == 33


# --------------------------------------------------------------------- export


async def test_build_archive_contents_and_sanitization(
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
    assert isinstance(bundle, ArchiveBundle)
    assert bundle.filename == f"nemesisx-engagement-{seeded.engagement.id}.nmx"
    assert bundle.sha256 == hashlib.sha256(bundle.content).hexdigest()

    manifest = bundle.manifest
    assert manifest["format"] == ARCHIVE_FORMAT
    assert manifest["engagement_id"] == str(seeded.engagement.id)
    assert manifest["engagement_name"] == "Q4 External Red Team"
    assert manifest["workspace"] == {
        "id": str(seeded.workspace.id),
        "slug": seeded.workspace.slug,
        "name": seeded.workspace.name,
    }
    assert manifest["counts"] == {
        "checkpoints": 2,
        "findings": 1,
        "assets": 1,
        "evidence_capsules": 1,
        "playbooks": 1,
        "retest_runs": 1,
        "side_questions": 1,
        "audit_logs": 2,
        "blobs": 1,
    }
    assert manifest["redaction"]["applied"] is True
    assert manifest["skipped_blobs"] == 0

    with zipfile.ZipFile(io.BytesIO(bundle.content)) as archive:
        names = archive.namelist()
        assert names[0] == "manifest.json"
        assert names == [
            "manifest.json",
            *DATA_FILE_NAMES,
            f"blobs/{seeded.blob_sha}",
        ]
        assert archive.read(f"blobs/{seeded.blob_sha}") == seeded.blob
        info = archive.getinfo("data/findings.json")
        assert info.date_time == (2020, 1, 1, 0, 0, 0)
        assert (info.external_attr >> 16) & 0o777 == 0o644

        manifest_from_zip = json.loads(archive.read("manifest.json"))
        assert manifest_from_zip["format"] == ARCHIVE_FORMAT
        assert [entry["path"] for entry in manifest_from_zip["files"]] == sorted(
            set(names) - {"manifest.json"}
        )
        for entry in manifest_from_zip["files"]:
            payload = archive.read(entry["path"])
            assert entry["sha256"] == hashlib.sha256(payload).hexdigest()
            assert entry["size"] == len(payload)

        docs = {
            name: json.loads(archive.read(name))
            for name in DATA_FILE_NAMES
        }
        data_text = "\n".join(
            archive.read(name).decode("utf-8") for name in DATA_FILE_NAMES
        )

    for leaked in (
        "super-secret-token",
        "hunter2",
        "sk-1234567890",
        "secret-abc",
        "topsecretvalue",
        "assetsecrettoken",
        "sid=abcdef123456",
    ):
        assert leaked not in data_text
    assert "[REDACTED]" in data_text

    engagement_doc = docs["data/engagement.json"]
    assert engagement_doc["name"] == "Q4 External Red Team"
    assert engagement_doc["token_usage"]["total_tokens"] == 123

    assets_doc = docs["data/assets.json"]
    assert len(assets_doc) == 1
    assert assets_doc[0]["custom_attrs"]["api_key"] == "[REDACTED]"
    assert assets_doc[0]["custom_attrs"]["owner"] == "blue-team"
    assert (
        assets_doc[0]["custom_attrs"]["note"]
        == "Authorization: Bearer [REDACTED]"
    )

    checkpoints_doc = docs["data/checkpoints.json"]
    assert len(checkpoints_doc) == 2
    child_doc = next(doc for doc in checkpoints_doc if doc["payload"].get("tool"))
    assert child_doc["state_snapshot"]["headers"]["Authorization"] == "[REDACTED]"
    assert child_doc["state_snapshot"]["headers"]["X-Trace"] == "ok"

    findings_doc = docs["data/findings.json"]
    assert len(findings_doc) == 1
    assert findings_doc[0]["fingerprint"] == "fp-sqli-login-001"

    capsules_doc = docs["data/evidence_capsules.json"]
    assert len(capsules_doc) == 1
    summary = capsules_doc[0]["summary_meta"]
    assert summary["request"]["headers"]["Authorization"] == "[REDACTED]"
    assert summary["request"]["headers"]["X-Trace"] == "ok"
    assert summary["request"]["headers"]["Cookie"] == "[REDACTED]"
    assert summary["variables"] == {"password": "[REDACTED]", "username": "admin"}
    assert summary["token_usage"] == {"total_tokens": 42}
    assert capsules_doc[0]["s3_object_key"].endswith(".gz")

    audit_docs = docs["data/audit_logs.json"]
    assert len(audit_docs) == 2
    assert {doc["resource_type"] for doc in audit_docs} == {"finding", "engagement"}
    finding_audit = next(
        doc for doc in audit_docs if doc["resource_type"] == "finding"
    )
    assert finding_audit["before_snapshot"]["api_key"] == "[REDACTED]"
    assert finding_audit["before_snapshot"]["status"] == "TRIAGING"
    assert finding_audit["after_snapshot"]["Authorization"] == "[REDACTED]"
    assert finding_audit["after_snapshot"]["status"] == "CONFIRMED"


async def test_archive_is_deterministic_across_builds(
    db_session: AsyncSession, tmp_path: Path
) -> None:
    seeded = await _seed(db_session, tmp_path)
    store = LocalEvidenceStore(str(tmp_path / "evidence"))
    first = await build_engagement_archive(
        db_session,
        engagement=seeded.engagement,
        workspace=seeded.workspace,
        evidence_store=store,
    )
    second = await build_engagement_archive(
        db_session,
        engagement=seeded.engagement,
        workspace=seeded.workspace,
        evidence_store=store,
    )
    assert first.filename == second.filename
    with (
        zipfile.ZipFile(io.BytesIO(first.content)) as zf1,
        zipfile.ZipFile(io.BytesIO(second.content)) as zf2,
    ):
        assert zf1.namelist() == zf2.namelist()
        for name in zf1.namelist():
            if name == "manifest.json":
                m1 = json.loads(zf1.read(name))
                m2 = json.loads(zf2.read(name))
                m1.pop("created_at")
                m2.pop("created_at")
                assert m1 == m2
            else:
                assert zf1.read(name) == zf2.read(name)


async def test_archive_skips_missing_blob_without_failing(
    db_session: AsyncSession, tmp_path: Path
) -> None:
    seeded = await _seed(db_session, tmp_path)
    empty_store = LocalEvidenceStore(str(tmp_path / "empty-evidence"))
    bundle = await build_engagement_archive(
        db_session,
        engagement=seeded.engagement,
        workspace=seeded.workspace,
        evidence_store=empty_store,
    )
    assert bundle.manifest["counts"]["blobs"] == 0
    assert bundle.manifest["skipped_blobs"] == 1
    with zipfile.ZipFile(io.BytesIO(bundle.content)) as archive:
        assert not any(
            name.startswith("blobs/") for name in archive.namelist()
        )
