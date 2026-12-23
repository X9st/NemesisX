"""API tests: engagement create/fork, side questions and finding triage triggers."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from types import SimpleNamespace

import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.domain.enums import (
    AssetSource,
    AssetType,
    CheckpointNodeType,
    EngagementStatus,
    EvidenceCapsuleType,
    FindingStatus,
    OperationMode,
    Severity,
)
from app.domain.models.asset import Asset
from app.domain.models.audit import AuditLog
from app.domain.models.engagement import CheckpointNode, Engagement, SideQuestion
from app.domain.models.finding import EvidenceCapsule, Finding, Playbook, RetestRun
from app.domain.models.memory import ExperienceMemory
from app.engine.state import CheckpointStateSnapshot
from app.main import create_app
from tests.engine_fakes import FakeGateway, ScriptedRouter, make_test_engine
from tests.helpers import (
    bearer,
    create_user_and_join,
    create_workspace,
    problem,
    register,
)


@pytest_asyncio.fixture()
async def engine_api(_clean_database: None) -> AsyncIterator[SimpleNamespace]:
    router = ScriptedRouter(usage_tokens=5)
    gateway = FakeGateway()
    engine = make_test_engine(router, gateway)
    application = create_app(Settings(), engine=engine)
    transport = ASGITransport(app=application)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield SimpleNamespace(client=client, router=router, gateway=gateway, engine=engine)


async def _setup_workspace_engagement(
    client: AsyncClient, *, mode: str = "ACTIVE_VERIFY"
) -> tuple[str, str, uuid.UUID]:
    owner_token, owner = await register(client, "eng-owner@example.com")
    workspace = await create_workspace(client, owner_token, "Engine WS")
    response = await client.post(
        f"/api/v1/workspaces/{workspace['id']}/engagements",
        json={
            "name": "IDOR Assessment",
            "description": "Find IDOR on order details",
            "operation_mode": mode,
            "safety_policy": {"max_steps": 5},
        },
        headers=bearer(owner_token),
    )
    assert response.status_code == 201, response.text
    return owner_token, workspace["id"], uuid.UUID(response.json()["data"]["id"])


async def test_create_engagement_and_fork_endpoint_with_rbac(
    engine_api: SimpleNamespace, db_session: AsyncSession
) -> None:
    client: AsyncClient = engine_api.client
    owner_token, workspace_id, engagement_id = await _setup_workspace_engagement(client)

    listed = await client.get(
        f"/api/v1/workspaces/{workspace_id}/engagements", headers=bearer(owner_token)
    )
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()["data"]] == [str(engagement_id)]

    fetched = await client.get(f"/api/v1/engagements/{engagement_id}", headers=bearer(owner_token))
    assert fetched.status_code == 200
    assert fetched.json()["data"]["status"] == "DRAFT"
    assert fetched.json()["data"]["operation_mode"] == "ACTIVE_VERIFY"

    # Root checkpoint to fork from.
    root_snapshot = CheckpointStateSnapshot(
        active_goals=["Find IDOR on order details"],
        working_memory_summary="Engagement IDOR Assessment initialized",
        discovered_endpoint_ids=[],
    )
    root = CheckpointNode(
        engagement_id=engagement_id,
        parent_id=None,
        branch_name="main",
        node_type=CheckpointNodeType.PLAN,
        state_snapshot=root_snapshot.model_dump(mode="json"),
        payload={"root": True},
    )
    db_session.add(root)
    await db_session.commit()

    fork_url = f"/api/v1/engagements/{engagement_id}/checkpoints/{root.id}/fork"
    forked = await client.post(
        fork_url,
        json={
            "branch_name": "branch-auth",
            "instruction_override": "Inject stolen JWT and retry order 10086",
            "injected_headers": {"Authorization": "Bearer jwt-123", "X-User-Id": "10086"},
        },
        headers=bearer(owner_token),
    )
    assert forked.status_code == 201, forked.text
    payload = forked.json()["data"]
    assert payload["branch_name"] == "branch-auth"
    assert payload["parent_checkpoint_id"] == str(root.id)
    checkpoint = payload["checkpoint"]
    assert checkpoint["node_type"] == "HUMAN_INTERVENTION"
    assert checkpoint["parent_id"] == str(root.id)
    assert checkpoint["state_snapshot"]["auth_context"] == {
        "Authorization": "[REDACTED]",
        "X-User-Id": "[REDACTED]",
    }
    assert "Inject stolen JWT" in checkpoint["state_snapshot"]["working_memory_summary"]
    assert (
        "Inject stolen JWT and retry order 10086" in checkpoint["payload"]["instruction_override"]
    )
    assert checkpoint["payload"]["injected_header_keys"] == ["Authorization", "X-User-Id"]

    # Audit entry records metadata only (no injected secret values).
    audit_rows = (
        (
            await db_session.execute(
                select(AuditLog).where(AuditLog.action == "engagement.branch.forked")
            )
        )
        .scalars()
        .all()
    )
    assert len(audit_rows) == 1
    snapshot_after = audit_rows[0].after_snapshot or {}
    assert snapshot_after["branch_name"] == "branch-auth"
    assert snapshot_after["injected_header_keys"] == ["Authorization", "X-User-Id"]
    assert "jwt-123" not in str(snapshot_after)

    # Duplicate branch name conflicts.
    duplicate = await client.post(
        fork_url, json={"branch_name": "branch-auth"}, headers=bearer(owner_token)
    )
    assert duplicate.status_code == 409
    assert problem(duplicate)["code"] == "conflict"

    # Strict body validation.
    bad_headers = await client.post(
        fork_url,
        json={"branch_name": "branch-bad", "injected_headers": {"X-Test": "a\nb"}},
        headers=bearer(owner_token),
    )
    assert bad_headers.status_code == 422

    unknown_checkpoint = await client.post(
        f"/api/v1/engagements/{engagement_id}/checkpoints/{uuid.uuid4()}/fork",
        json={"branch_name": "branch-missing"},
        headers=bearer(owner_token),
    )
    assert unknown_checkpoint.status_code == 404

    # Non-member cannot see the engagement (404).
    outsider_token, _ = await register(client, "eng-outsider@example.com")
    await create_workspace(client, outsider_token, "Outsider WS")
    hidden = await client.post(
        fork_url, json={"branch_name": "branch-x"}, headers=bearer(outsider_token)
    )
    assert hidden.status_code == 404

    # Auditor can read but cannot fork (403).
    auditor_token, _ = await create_user_and_join(
        client, owner_token, workspace_id, "eng-auditor@example.com", "SECURITY_AUDITOR"
    )
    assert (
        await client.get(
            f"/api/v1/engagements/{engagement_id}/checkpoints", headers=bearer(auditor_token)
        )
    ).status_code == 200
    forbidden = await client.post(
        fork_url, json={"branch_name": "branch-deny"}, headers=bearer(auditor_token)
    )
    assert forbidden.status_code == 403
    assert problem(forbidden)["code"] == "forbidden"


async def test_side_questions_persist_without_polluting_main_dag(
    engine_api: SimpleNamespace, db_session: AsyncSession
) -> None:
    client: AsyncClient = engine_api.client
    owner_token, workspace_id, engagement_id = await _setup_workspace_engagement(client)
    snapshot = CheckpointStateSnapshot(
        active_goals=["Find IDOR on order details"],
        working_memory_summary="Fetched 403 from /api/v1/orders/10086",
        attempted_action_hashes=["a" * 64],
        discovered_endpoint_ids=["asset-1"],
    )
    checkpoint = CheckpointNode(
        engagement_id=engagement_id,
        branch_name="main",
        node_type=CheckpointNodeType.TOOL_CALL,
        state_snapshot=snapshot.model_dump(mode="json"),
        payload={"tool": "replay_http"},
    )
    db_session.add(checkpoint)
    await db_session.commit()

    engine_api.router.push(
        "SIDE_QUESTION",
        "The 403 response leaks the backend framework version in the Server header.",
    )
    response = await client.post(
        f"/api/v1/engagements/{engagement_id}/side-questions",
        json={
            "question": "Does the 403 reveal the backend framework?",
            "checkpoint_node_id": str(checkpoint.id),
        },
        headers=bearer(owner_token),
    )
    assert response.status_code == 201, response.text
    data = response.json()["data"]
    assert data["question_md"] == "Does the 403 reveal the backend framework?"
    assert "framework version" in data["answer_md"]
    assert data["checkpoint_node_id"] == str(checkpoint.id)
    assert data["engagement_id"] == str(engagement_id)
    assert data["asked_by_user_id"] == data["asked_by_user_id"]

    side_requests = engine_api.router.requests_for("SIDE_QUESTION")
    assert len(side_requests) == 1
    assert side_requests[0].metadata["prompt_role"] == "side_question"
    prompt = side_requests[0].messages[0].content
    assert "Does the 403 reveal the backend framework?" in prompt
    assert "Fetched 403 from /api/v1/orders/10086" in prompt
    # Main branch messages never include earlier strategist/operator transcript.
    assert not engine_api.router.requests_for("STRATEGIST")

    # Side question persisted separately; checkpoint_nodes and engagement untouched.
    rows = (await db_session.execute(select(SideQuestion))).scalars().all()
    assert len(rows) == 1
    assert rows[0].question_md == data["question_md"]
    nodes = (await db_session.execute(select(CheckpointNode))).scalars().all()
    assert len(nodes) == 1
    assert nodes[0].id == checkpoint.id
    stored_snapshot = CheckpointStateSnapshot.model_validate(nodes[0].state_snapshot)
    assert stored_snapshot.attempted_action_hashes == ["a" * 64]
    assert stored_snapshot.working_memory_summary == "Fetched 403 from /api/v1/orders/10086"

    # Unknown checkpoint -> 404; auditor can use read-only channel.
    missing = await client.post(
        f"/api/v1/engagements/{engagement_id}/side-questions",
        json={"question": "anything", "checkpoint_node_id": str(uuid.uuid4())},
        headers=bearer(owner_token),
    )
    assert missing.status_code == 404
    auditor_token, _ = await create_user_and_join(
        client, owner_token, workspace_id, "sq-auditor@example.com", "SECURITY_AUDITOR"
    )
    engine_api.router.push("SIDE_QUESTION", "Read-only answer")
    auditor_resp = await client.post(
        f"/api/v1/engagements/{engagement_id}/side-questions",
        json={"question": "Read only check?"},
        headers=bearer(auditor_token),
    )
    assert auditor_resp.status_code == 201
    assert auditor_resp.json()["data"]["answer_md"] == "Read-only answer"


async def test_patch_finding_confirmed_triggers_compiler_and_memory(
    engine_api: SimpleNamespace, db_session: AsyncSession
) -> None:
    client: AsyncClient = engine_api.client
    owner_token, _ = await register(client, "find-owner@example.com")
    workspace = await create_workspace(client, owner_token, "Finding WS")
    workspace_id = uuid.UUID(workspace["id"])
    operator_token, operator_user = await create_user_and_join(
        client, owner_token, workspace["id"], "find-operator@example.com", "REDTEAM_OPERATOR"
    )
    auditor_token, _ = await create_user_and_join(
        client, owner_token, workspace["id"], "find-auditor@example.com", "SECURITY_AUDITOR"
    )
    outsider_token, _ = await register(client, "find-outsider@example.com")
    await create_workspace(client, outsider_token, "Outsider Find WS")

    engagement = Engagement(
        workspace_id=workspace_id,
        name="Finding Engagement",
        operation_mode=OperationMode.ACTIVE_VERIFY,
        status=EngagementStatus.RUNNING,
    )
    asset = Asset(
        workspace_id=workspace_id,
        asset_type=AssetType.WEB_APP,
        identifier="http://127.0.0.1:8000",
        normalized_host="127.0.0.1",
        source=AssetSource.DISCOVERED,
        tech_stack=["fastapi"],
        tags=[],
        custom_attrs={},
        risk_score=5.0,
    )
    db_session.add_all([engagement, asset])
    await db_session.flush()
    finding = Finding(
        workspace_id=workspace_id,
        engagement_id=engagement.id,
        asset_id=asset.id,
        fingerprint="d" * 64,
        title="Order detail IDOR leaks owner phone",
        vuln_class="IDOR",
        severity=Severity.HIGH,
        cvss_score=8.1,
        status=FindingStatus.TRIAGING,
        description_md="GET /api/v1/orders/10086 returned owner phone",
        remediation_md="Enforce ownership checks",
    )
    db_session.add(finding)
    await db_session.flush()
    db_session.add(
        EvidenceCapsule(
            finding_id=finding.id,
            capsule_type=EvidenceCapsuleType.HTTP_TRAFFIC,
            s3_object_key="runner://sha",
            sha256_checksum="e" * 64,
            summary_meta={
                "request": {
                    "method": "GET",
                    "url": "http://127.0.0.1:8000/api/v1/orders/10086",
                    "headers": {"Accept": "application/json"},
                    "body": "",
                },
                "assertions": {"status_code": 200, "jsonpath_exists": "$.data.owner_phone"},
            },
        )
    )
    await db_session.commit()
    finding_id = finding.id

    url = f"/api/v1/findings/{finding_id}/status"
    # Auditor lacks finding:triage_status -> 403; outsider gets hidden 404.
    forbidden = await client.patch(url, json={"status": "CONFIRMED"}, headers=bearer(auditor_token))
    assert forbidden.status_code == 403
    hidden = await client.patch(url, json={"status": "CONFIRMED"}, headers=bearer(outsider_token))
    assert hidden.status_code == 404

    # Invalid transition TRIAGING -> FIXED is rejected with 409.
    invalid = await client.patch(url, json={"status": "FIXED"}, headers=bearer(operator_token))
    assert invalid.status_code == 409
    assert problem(invalid)["code"] == "conflict"

    engine_api.gateway.playbook_verdict = "STILL_VULNERABLE"
    updated = await client.patch(url, json={"status": "CONFIRMED"}, headers=bearer(operator_token))
    assert updated.status_code == 200, updated.text
    data = updated.json()["data"]
    assert data["status"] == "CONFIRMED"
    assert data["vuln_class"] == "IDOR"

    # Playbook compile + 0-token self-check and memory distillation fired.
    playbooks = (
        (await db_session.execute(select(Playbook).where(Playbook.finding_id == finding_id)))
        .scalars()
        .all()
    )
    assert len(playbooks) == 1
    playbook = playbooks[0]
    assert playbook.is_verified is True
    assert playbook.last_run_status is not None
    assert playbook.last_run_status.value == "STILL_VULNERABLE"
    assert "/api/v1/orders/10086" in playbook.script_content
    retests = (await db_session.execute(select(RetestRun))).scalars().all()
    assert len(retests) == 1 and retests[0].token_cost == 0
    memories = (await db_session.execute(select(ExperienceMemory))).scalars().all()
    assert len(memories) == 1
    assert memories[0].vuln_class == "IDOR"
    assert memories[0].workspace_id == workspace_id
    assert len(engine_api.gateway.playbook_calls) == 1

    audits = (
        (
            await db_session.execute(
                select(AuditLog).where(AuditLog.action == "finding.status.changed")
            )
        )
        .scalars()
        .all()
    )
    assert len(audits) == 1
    assert audits[0].before_snapshot == {"status": "TRIAGING"}
    assert audits[0].after_snapshot == {"status": "CONFIRMED"}
    assert audits[0].actor_user_id == uuid.UUID(operator_user["id"])

    # Same-status PATCH is an idempotent no-op (no second playbook self-check).
    again = await client.patch(url, json={"status": "CONFIRMED"}, headers=bearer(operator_token))
    assert again.status_code == 200
    assert len(engine_api.gateway.playbook_calls) == 1
