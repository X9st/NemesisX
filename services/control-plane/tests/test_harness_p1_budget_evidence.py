"""Regression tests for P1 global budget governance and evidence closure."""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import os
import socket
import uuid
import zipfile
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.archive import build_engagement_archive
from app.core.config import Settings
from app.domain.enums import EngagementStatus
from app.domain.models.engagement import CheckpointNode, Engagement
from app.domain.models.finding import EvidenceCapsule
from app.domain.models.identity import Workspace
from app.engine.llm_router import LLMResponse, LLMUsage
from app.engine.memory import HashEmbedder
from app.engine.orchestrator import Orchestrator, OrchestratorConfig
from app.engine.runner_bridge import HubRunnerGateway, ReplayOutcome
from app.engine.tools import build_default_tool_registry
from app.infra.db import get_sessionmaker
from app.infra.evidence_store import (
    LocalEvidenceStore,
    S3EvidenceStore,
    evidence_object_key,
)
from app.infra.runner_hub import RunnerSessionHub
from tests.engine_fakes import FakeGateway, ScriptedRouter
from tests.helpers import bearer, create_workspace, register


def _orchestrator(router: Any, gateway: Any, **config: Any) -> Orchestrator:
    return Orchestrator(
        session_factory=get_sessionmaker(),
        router=router,
        tools=build_default_tool_registry(),
        gateway=gateway,
        embedder=HashEmbedder(),
        config=OrchestratorConfig(**config),
    )


async def _create_engagement(
    client: AsyncClient,
    email: str,
    *,
    mode: str = "ACTIVE_VERIFY",
    safety_policy: dict[str, Any] | None = None,
) -> tuple[str, str, uuid.UUID]:
    token, _ = await register(client, email)
    workspace = await create_workspace(client, token, "P1 Harness WS")
    response = await client.post(
        f"/api/v1/workspaces/{workspace['id']}/engagements",
        json={
            "name": "P1 Harness Engagement",
            "description": "Test https://target.example",
            "operation_mode": mode,
            "safety_policy": safety_policy or {},
            "skill_ids": [],
            "mcp_server_ids": [],
            "custom_tool_ids": [],
        },
        headers=bearer(token),
    )
    assert response.status_code == 201, response.text
    return token, workspace["id"], uuid.UUID(response.json()["data"]["id"])


class ConcurrentBudgetRouter(ScriptedRouter):
    """Always keeps Worker branches probing until the global budget stops them."""

    def __init__(self, *, branches: int = 2, usage_tokens: int = 5) -> None:
        super().__init__(usage_tokens=usage_tokens)
        self._branches = branches
        self._main_calls = 0
        self._op_seq = 0
        self._op_lock = asyncio.Lock()

    def _reply(self, payload: Any) -> LLMResponse:
        return LLMResponse(
            content=json.dumps(payload, ensure_ascii=False),
            endpoint_id="scripted",
            provider="MOCK",
            model="scripted",
            usage=LLMUsage(
                prompt_tokens=self.usage_tokens,
                completion_tokens=self.usage_tokens,
            ),
            latency_ms=1,
            invocation_log_ids=[],
        )

    async def complete(self, request: Any) -> LLMResponse:
        metadata = request.metadata if isinstance(request.metadata, dict) else {}
        if metadata.get("prompt_role") == "planning_intake":
            return await super().complete(request)
        self.requests.append(request)
        prompt = request.messages[0].content if request.messages else ""
        if request.role == "STRATEGIST":
            if "子探索分支约束" in prompt:
                return self._reply(
                    {"action": "assign", "task": "worker probe", "goal": "probe"}
                )
            self._main_calls += 1
            if self._main_calls == 1:
                branches = [
                    {"title": f"方向 {index}", "objective": f"worker objective {index}"}
                    for index in range(self._branches)
                ]
                return self._reply(
                    {
                        "action": "dispatch",
                        "summary": "dispatch two worker directions",
                        "branches": branches,
                    }
                )
            return self._reply({"action": "finalize", "summary": "main done"})
        if request.role == "OPERATOR":
            async with self._op_lock:
                self._op_seq += 1
                seq = self._op_seq
            return self._reply(
                {
                    "tool": "replay_http",
                    "arguments": {
                        "method": "GET",
                        "url": f"https://target.example/p{seq}",
                    },
                }
            )
        return self._reply({"confirmed": False, "confidence": 0.1})


def _not_found_gateway() -> FakeGateway:
    gateway = FakeGateway()

    async def responder(**call: Any) -> ReplayOutcome:
        return ReplayOutcome(
            status_code=404,
            body="not found",
            url=call["url"],
            method="GET",
        )

    gateway.replay_responder = responder
    return gateway


async def test_global_token_budget_stops_concurrent_workers(
    client: AsyncClient, db_session: Any
) -> None:
    _token, _ws, engagement_id = await _create_engagement(
        client,
        "p1-global-token@example.com",
        safety_policy={
            "token_budget": 35,
            "max_steps": 100,
            "max_concurrency": 2,
        },
    )
    router = ConcurrentBudgetRouter(branches=2)
    gateway = _not_found_gateway()
    summary = await _orchestrator(router, gateway).run_engagement(engagement_id)
    assert summary.status == "COMPLETED", summary.final_summary
    assert summary.terminal_reason == "TOKEN_BUDGET_EXCEEDED"
    assert 2 <= len(router.requests_for("STRATEGIST")) <= 3
    assert len(gateway.replay_calls) <= 2

    async with get_sessionmaker()() as session:
        engagement = await session.get(Engagement, engagement_id)
        assert engagement is not None
        assert engagement.status is EngagementStatus.COMPLETED
        assert engagement.terminal_reason == "TOKEN_BUDGET_EXCEEDED"
        assert 35 <= engagement.budget_tokens_used <= 50
        branches = (
            (
                await session.execute(
                    select(CheckpointNode).where(
                        CheckpointNode.engagement_id == engagement_id
                    )
                )
            )
            .scalars()
            .all()
        )
    assert len(branches) > 0


async def test_global_step_budget_stops_concurrent_workers(
    client: AsyncClient, db_session: Any
) -> None:
    _token, _ws, engagement_id = await _create_engagement(
        client,
        "p1-global-steps@example.com",
        safety_policy={
            "token_budget": 100000,
            "max_steps": 2,
            "max_concurrency": 2,
        },
    )
    router = ConcurrentBudgetRouter(branches=2)
    gateway = _not_found_gateway()
    summary = await _orchestrator(router, gateway).run_engagement(engagement_id)
    assert summary.status == "COMPLETED", summary.final_summary
    assert summary.terminal_reason == "MAX_STEPS_EXCEEDED"
    assert 1 <= len(gateway.replay_calls) <= 2
    async with get_sessionmaker()() as session:
        engagement = await session.get(Engagement, engagement_id)
        assert engagement is not None
        assert engagement.terminal_reason == "MAX_STEPS_EXCEEDED"
        assert 1 <= engagement.steps_used <= 2
        assert engagement.steps_used == len(gateway.replay_calls)
        branches = (
            (
                await session.execute(
                    select(CheckpointNode).where(
                        CheckpointNode.engagement_id == engagement_id
                    )
                )
            )
            .scalars()
            .all()
        )
    assert len(branches) > 0


async def test_hub_gateway_resolves_uploaded_evidence_object_key() -> None:
    hub = RunnerSessionHub()
    await hub.record_evidence(
        runner_id="runner-1",
        engagement_id="eng-1",
        evidence_id="ev-1",
        content_type="application/gzip+http",
        object_key="eng-1/ev-1.gz",
        sha256_hex="a" * 64,
        size=128,
    )
    gateway = HubRunnerGateway(hub)
    assert (
        await gateway.evidence_object_key(engagement_id="eng-1", sha256="a" * 64)
        == "eng-1/ev-1.gz"
    )
    assert (
        await gateway.evidence_object_key(engagement_id="eng-2", sha256="a" * 64)
        is None
    )


async def _run_finding_flow_with_evidence(
    client: AsyncClient,
    email: str,
    *,
    blob: bytes,
    key_suffix: str,
) -> tuple[uuid.UUID, uuid.UUID, str, str]:
    token, ws_id, engagement_id = await _create_engagement(client, email)
    blob_sha = hashlib.sha256(blob).hexdigest()
    object_key = evidence_object_key(str(engagement_id), key_suffix)
    router = ScriptedRouter(usage_tokens=5)
    router.push(
        "STRATEGIST",
        {"action": "assign", "task": "Fetch order", "goal": "confirm IDOR"},
        {"action": "finalize", "summary": "confirmed"},
    )
    router.push(
        "OPERATOR",
        {
            "tool": "replay_http",
            "arguments": {
                "method": "GET",
                "url": "https://target.example/api/v1/orders/1002",
            },
        },
    )
    router.push(
        "VERIFIER",
        {
            "confirmed": True,
            "confidence": 0.95,
            "title": "订单接口水平越权",
            "vuln_class": "IDOR",
            "severity": "HIGH",
            "cvss_score": 8.1,
            "description_md": "低权账号读取他人订单",
            "remediation_md": "校验订单归属",
            "assertions": {"status_code": 200},
        },
    )
    gateway = FakeGateway()

    async def responder(**call: Any) -> ReplayOutcome:
        return ReplayOutcome(
            status_code=200,
            headers={"Content-Type": "application/json"},
            body='{"data":{"owner_phone":"13800000000"}}',
            url=call["url"],
            method="GET",
            evidence_sha256=blob_sha,
            evidence_object_key=object_key,
        )

    gateway.replay_responder = responder
    gateway.evidence_object_keys[(str(engagement_id), blob_sha)] = object_key
    summary = await _orchestrator(router, gateway).run_engagement(engagement_id)
    assert summary.status == "COMPLETED", summary.final_summary
    async with get_sessionmaker()() as session:
        capsule = await session.scalar(select(EvidenceCapsule))
        assert capsule is not None
        assert capsule.s3_object_key == object_key
        assert not capsule.s3_object_key.startswith("runner://")
    assert token
    return engagement_id, uuid.UUID(ws_id), object_key, blob_sha


async def test_archive_packages_engine_evidence_blob_from_local_store(
    client: AsyncClient, tmp_path: Path
) -> None:
    blob = os.urandom(2048)
    engagement_id, ws_id, object_key, blob_sha = await _run_finding_flow_with_evidence(
        client,
        "p1-evidence-local@example.com",
        blob=blob,
        key_suffix=f"ev-{uuid.uuid4()}",
    )
    store = LocalEvidenceStore(str(tmp_path / "evidence"))
    await store.put(object_key, blob, "application/gzip+http", blob_sha)
    async with get_sessionmaker()() as session:
        engagement = await session.get(Engagement, engagement_id)
        workspace = await session.get(Workspace, ws_id)
        assert engagement is not None and workspace is not None
        bundle = await build_engagement_archive(
            session,
            engagement=engagement,
            workspace=workspace,
            evidence_store=store,
        )
    with zipfile.ZipFile(io.BytesIO(bundle.content)) as archive:
        assert f"blobs/{blob_sha}" in archive.namelist()
        assert archive.read(f"blobs/{blob_sha}") == blob
        assert bundle.manifest["skipped_blobs"] == 0


def _minio_reachable(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=0.5):
            return True
    except OSError:
        return False


async def test_archive_packages_engine_evidence_blob_from_minio(
    client: AsyncClient,
) -> None:
    settings = Settings()
    host_port = settings.s3_endpoint.split("://", 1)[-1]
    host, port_str = host_port.split(":")
    if not _minio_reachable(host, int(port_str)):
        pytest.skip(
            "MinIO is not reachable; start it with docker compose up -d minio minio-init"
        )
    store = S3EvidenceStore(
        endpoint=host_port,
        access_key=settings.s3_access_key,
        secret_key=settings.s3_secret_key,
        bucket=settings.s3_bucket,
    )
    blob = os.urandom(4096)
    engagement_id, ws_id, object_key, blob_sha = await _run_finding_flow_with_evidence(
        client,
        "p1-evidence-minio@example.com",
        blob=blob,
        key_suffix=f"ev-minio-{uuid.uuid4()}",
    )
    await store.put(object_key, blob, "application/gzip+http", blob_sha)
    assert await store.get(object_key) == blob
    async with get_sessionmaker()() as session:
        engagement = await session.get(Engagement, engagement_id)
        workspace = await session.get(Workspace, ws_id)
        assert engagement is not None and workspace is not None
        bundle = await build_engagement_archive(
            session,
            engagement=engagement,
            workspace=workspace,
            evidence_store=store,
        )
    with zipfile.ZipFile(io.BytesIO(bundle.content)) as archive:
        assert f"blobs/{blob_sha}" in archive.namelist()
        assert archive.read(f"blobs/{blob_sha}") == blob
    assert bundle.manifest["skipped_blobs"] == 0
