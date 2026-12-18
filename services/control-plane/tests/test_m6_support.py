"""Milestone 6 backend support tests: 24h JWT, runner removal, LLM probe."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from types import SimpleNamespace
from typing import Any

import httpx
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.api import llm_endpoints as llm_api
from app.core.config import Settings
from app.domain.enums import RunnerStatus
from app.domain.models.audit import AuditLog
from app.domain.models.infra import RunnerNode
from app.engine.llm_probe import ProbeResult, probe_llm_connection
from app.infra.runner_hub import RunnerSessionHub
from app.main import create_app
from tests.engine_fakes import FakeGateway, ScriptedRouter, make_test_engine
from tests.helpers import bearer, create_user_and_join, create_workspace, register


@pytest_asyncio.fixture()
async def api(_clean_database: None) -> AsyncIterator[SimpleNamespace]:
    hub = RunnerSessionHub()
    engine = make_test_engine(ScriptedRouter(), FakeGateway(), hub=hub)
    application = create_app(Settings(), engine=engine)
    transport = ASGITransport(app=application)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield SimpleNamespace(client=client, engine=engine, hub=hub)


async def _setup(client: AsyncClient) -> tuple[str, str]:
    token, _ = await register(client, "m6-owner@example.com")
    workspace = await create_workspace(client, token, "M6 WS")
    return token, workspace["id"]


async def test_jwt_default_expiry_is_24_hours(client: AsyncClient) -> None:
    token, _ = await register(client, "jwt-24h@example.com")
    assert token
    login = await client.post(
        "/api/v1/auth/login",
        json={"email": "jwt-24h@example.com", "password": "Str0ngPass!2026"},
    )
    assert login.status_code == 200
    assert login.json()["data"]["expires_in"] == 86400


async def test_delete_runner_only_offline_and_permissions(
    api: SimpleNamespace, db_session: Any
) -> None:
    client: AsyncClient = api.client
    admin_token, ws_id = await _setup(client)
    ws_uuid = uuid.UUID(ws_id)

    offline = RunnerNode(
        workspace_id=ws_uuid,
        name="offline-node",
        labels={"pool": "lab"},
        status=RunnerStatus.OFFLINE,
    )
    stale_online = RunnerNode(
        workspace_id=ws_uuid, name="stale-node", labels={}, status=RunnerStatus.ONLINE
    )
    hub_online = RunnerNode(
        workspace_id=ws_uuid, name="online-node", labels={}, status=RunnerStatus.ONLINE
    )
    global_offline = RunnerNode(
        workspace_id=None, name="global-node", labels={}, status=RunnerStatus.OFFLINE
    )
    db_session.add_all([offline, stale_online, hub_online, global_offline])
    await db_session.commit()
    offline_id = offline.id
    stale_id = stale_online.id
    hub_online_id = hub_online.id
    global_id = global_offline.id
    connection = await api.hub.register(str(hub_online_id))

    # Online (hub connected) node cannot be removed.
    refused_online = await client.delete(
        f"/api/v1/runners/{hub_online_id}", headers=bearer(admin_token)
    )
    assert refused_online.status_code == 409
    assert refused_online.json()["code"] == "conflict"

    # Stale ONLINE status (hub disconnected) is rejected as well.
    refused_stale = await client.delete(
        f"/api/v1/runners/{stale_id}", headers=bearer(admin_token)
    )
    assert refused_stale.status_code == 409

    # Auditor cannot remove nodes.
    auditor_token, _ = await create_user_and_join(
        client, admin_token, ws_id, "m6-auditor@example.com", "SECURITY_AUDITOR"
    )
    denied = await client.delete(
        f"/api/v1/runners/{offline_id}", headers=bearer(auditor_token)
    )
    assert denied.status_code == 403

    # Outsider sees 404.
    outsider_token, _ = await register(client, "m6-outsider@example.com")
    outsider = await client.delete(
        f"/api/v1/runners/{offline_id}", headers=bearer(outsider_token)
    )
    assert outsider.status_code == 404

    # Workspace node offline -> removed with audit trail.
    removed = await client.delete(
        f"/api/v1/runners/{offline_id}", headers=bearer(admin_token)
    )
    assert removed.status_code == 200, removed.text
    assert removed.json()["data"] == {"id": str(offline_id), "deleted": True}
    db_session.expire_all()
    assert await db_session.get(RunnerNode, offline_id) is None
    audit = await db_session.scalar(
        select(AuditLog).where(AuditLog.action == "runner.removed")
    )
    assert audit is not None
    assert audit.resource_id == str(offline_id)
    assert audit.after_snapshot is not None
    assert audit.after_snapshot["name"] == "offline-node"

    # Global node: non-admin member cannot see/remove it; system admin can.
    non_admin_owner, _ = await create_user_and_join(
        client, admin_token, ws_id, "m6-owner2@example.com", "WORKSPACE_OWNER"
    )
    global_denied = await client.delete(
        f"/api/v1/runners/{global_id}", headers=bearer(non_admin_owner)
    )
    assert global_denied.status_code == 404
    global_removed = await client.delete(
        f"/api/v1/runners/{global_id}", headers=bearer(admin_token)
    )
    assert global_removed.status_code == 200
    missing = await client.delete(
        f"/api/v1/runners/{uuid.uuid4()}", headers=bearer(admin_token)
    )
    assert missing.status_code == 404
    await api.hub.unregister(str(hub_online_id), connection)


def _mock_client(handler: Any) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def test_probe_llm_connection_per_provider_requests() -> None:
    seen: list[tuple[str, str, dict[str, str]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, str(request.url), dict(request.headers)))
        return httpx.Response(200, json={"data": []})

    async with _mock_client(handler) as client:
        openai = await probe_llm_connection(
            provider="OPENAI_COMPAT",
            base_url="https://api.example.com/v1/",
            model_name="gpt-x",
            api_key="sk-test-123",
            client=client,
        )
        anthropic = await probe_llm_connection(
            provider="ANTHROPIC",
            base_url="https://api.anthropic.com",
            api_key="sk-ant-123",
            client=client,
        )
        gemini = await probe_llm_connection(
            provider="GEMINI",
            base_url="https://generativelanguage.googleapis.com",
            api_key="gem-key",
            client=client,
        )
        ollama = await probe_llm_connection(
            provider="OLLAMA", base_url="http://localhost:11434", client=client
        )

    assert openai.ok and openai.status_code == 200 and openai.latency_ms >= 0
    assert anthropic.ok and gemini.ok and ollama.ok
    assert seen[0][1] == "https://api.example.com/v1/models"
    assert seen[0][2].get("authorization") == "Bearer sk-test-123"
    assert seen[1][1] == "https://api.anthropic.com/v1/models"
    assert seen[1][2].get("x-api-key") == "sk-ant-123"
    assert seen[1][2].get("anthropic-version")
    assert seen[2][1] == "https://generativelanguage.googleapis.com/v1beta/models?key=gem-key"
    assert seen[3][1] == "http://localhost:11434/api/tags"


async def test_probe_llm_connection_error_mapping_and_redaction() -> None:
    def unauthorized(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, text="invalid key sk-secret-999")

    async with _mock_client(unauthorized) as client:
        failed = await probe_llm_connection(
            provider="OPENAI_COMPAT",
            base_url="https://api.example.com/v1",
            api_key="sk-secret-999",
            client=client,
        )
    assert failed.ok is False
    assert failed.status_code == 401
    assert "HTTP 401" in failed.message
    assert "sk-secret-999" not in failed.message

    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    async with _mock_client(boom) as client:
        network = await probe_llm_connection(
            provider="OLLAMA", base_url="http://localhost:11434", client=client
        )
    assert network.ok is False
    assert "网络连接失败" in network.message

    bad_scheme = await probe_llm_connection(
        provider="OPENAI_COMPAT", base_url="ftp://example.com"
    )
    assert bad_scheme.ok is False
    assert "http://" in bad_scheme.message
    bad_provider = await probe_llm_connection(provider="NOPE", base_url="https://x.test")
    assert bad_provider.ok is False


async def test_llm_endpoint_probe_api_with_secret_and_ephemeral_key(
    api: SimpleNamespace, db_session: Any, monkeypatch: Any
) -> None:
    client: AsyncClient = api.client
    token, ws_id = await _setup(client)
    secret = await client.post(
        f"/api/v1/workspaces/{ws_id}/secrets",
        json={
            "name": "openai-key",
            "secret_type": "LLM_KEY",
            "payload": {"api_key": "sk-vault-123"},
        },
        headers=bearer(token),
    )
    assert secret.status_code == 201, secret.text
    secret_id = secret.json()["data"]["id"]

    captured: list[dict[str, Any]] = []

    async def fake_probe(**kwargs: Any) -> ProbeResult:
        captured.append(kwargs)
        return ProbeResult(ok=True, latency_ms=128, status_code=200, message="连接成功")

    monkeypatch.setattr(llm_api, "probe_llm_connection", fake_probe)

    draft = await client.post(
        f"/api/v1/workspaces/{ws_id}/llm-endpoints/test",
        json={
            "provider": "OPENAI_COMPAT",
            "base_url": "https://api.example.com/v1/",
            "model_name": "gpt-x",
            "secret_vault_id": secret_id,
        },
        headers=bearer(token),
    )
    assert draft.status_code == 200, draft.text
    assert draft.json()["data"] == {
        "ok": True,
        "latency_ms": 128,
        "status_code": 200,
        "message": "连接成功",
    }
    assert captured[0]["api_key"] == "sk-vault-123"
    assert captured[0]["base_url"] == "https://api.example.com/v1"
    assert captured[0]["provider"] == "OPENAI_COMPAT"

    ephemeral = await client.post(
        f"/api/v1/workspaces/{ws_id}/llm-endpoints/test",
        json={
            "provider": "OLLAMA",
            "base_url": "http://localhost:11434",
            "api_key": "ephemeral-key",
        },
        headers=bearer(token),
    )
    assert ephemeral.status_code == 200
    assert captured[1]["api_key"] == "ephemeral-key"

    bad_url = await client.post(
        f"/api/v1/workspaces/{ws_id}/llm-endpoints/test",
        json={"provider": "OLLAMA", "base_url": "ftp://bad"},
        headers=bearer(token),
    )
    assert bad_url.status_code == 400
    bad_secret = await client.post(
        f"/api/v1/workspaces/{ws_id}/llm-endpoints/test",
        json={
            "provider": "OLLAMA",
            "base_url": "http://localhost:11434",
            "secret_vault_id": str(uuid.uuid4()),
        },
        headers=bearer(token),
    )
    assert bad_secret.status_code == 400

    operator_token, _ = await create_user_and_join(
        client, token, ws_id, "m6-operator@example.com", "REDTEAM_OPERATOR"
    )
    operator_denied = await client.post(
        f"/api/v1/workspaces/{ws_id}/llm-endpoints/test",
        json={"provider": "OLLAMA", "base_url": "http://localhost:11434"},
        headers=bearer(operator_token),
    )
    assert operator_denied.status_code == 403

    created = await client.post(
        f"/api/v1/workspaces/{ws_id}/llm-endpoints",
        json={
            "name": "Primary",
            "provider": "OPENAI_COMPAT",
            "tier": "TIER_2_WORKHORSE",
            "base_url": "https://api.example.com/v1",
            "model_name": "gpt-x",
            "secret_vault_id": secret_id,
        },
        headers=bearer(token),
    )
    assert created.status_code == 201, created.text
    endpoint_id = created.json()["data"]["id"]
    tested = await client.post(
        f"/api/v1/llm-endpoints/{endpoint_id}/test", headers=bearer(token)
    )
    assert tested.status_code == 200, tested.text
    assert tested.json()["data"]["ok"] is True
    assert captured[-1]["api_key"] == "sk-vault-123"
    audit = await db_session.scalar(
        select(AuditLog).where(AuditLog.action == "llm_endpoint.tested")
    )
    assert audit is not None
    assert audit.after_snapshot == {"ok": True, "latency_ms": 128, "status_code": 200}

    auditor_token, _ = await create_user_and_join(
        client, token, ws_id, "m6-llm-auditor@example.com", "SECURITY_AUDITOR"
    )
    audit_denied = await client.post(
        f"/api/v1/llm-endpoints/{endpoint_id}/test", headers=bearer(auditor_token)
    )
    assert audit_denied.status_code == 403
    missing = await client.post(
        f"/api/v1/llm-endpoints/{uuid.uuid4()}/test", headers=bearer(token)
    )
    assert missing.status_code == 404
