"""Built-in preset skills: seeding, immutability, toggles and usage stats."""

from __future__ import annotations

import uuid
from typing import Any

from httpx import AsyncClient
from sqlalchemy import select

from app.domain.enums import SkillSourceType
from app.domain.models.audit import AuditLog
from app.domain.models.extensions import Skill
from app.domain.services.builtin_skills import (
    BUILTIN_SKILLS_BY_KEY,
    sync_builtin_skills_for_all_workspaces,
)
from app.engine.memory import HashEmbedder
from app.engine.orchestrator import Orchestrator, OrchestratorConfig
from app.engine.tools import build_default_tool_registry
from app.infra.db import get_sessionmaker
from tests.engine_fakes import FakeGateway, ScriptedRouter
from tests.helpers import bearer, create_user_and_join, create_workspace, register

BUILTIN_NAMES = {
    "Web 攻击面测绘与信息收集",
    "API 认证与越权专项排查",
    "常见高危漏洞严谨验证",
    "源码风险线索复核",
}
BUILTIN_KEYS = {
    "web-recon-baseline",
    "api-authz-audit",
    "vuln-verify-workflow",
    "sast-triage-guide",
}


async def _setup(client: AsyncClient, email: str) -> tuple[str, str]:
    token, _ = await register(client, email)
    workspace = await create_workspace(client, token, "Builtin Skills WS")
    return token, workspace["id"]


def _build_orchestrator(router: ScriptedRouter) -> Orchestrator:
    return Orchestrator(
        session_factory=get_sessionmaker(),
        router=router,
        tools=build_default_tool_registry(),
        gateway=FakeGateway(),
        embedder=HashEmbedder(),
        config=OrchestratorConfig(),
    )


def _read_only_router() -> ScriptedRouter:
    router = ScriptedRouter()
    router.push(
        "STRATEGIST",
        {"action": "assign", "task": "Search known assets", "goal": "map surface"},
        {"action": "finalize", "summary": "done"},
    )
    router.push(
        "OPERATOR",
        {"tool": "search_assets", "arguments": {"query": "type = 'WEB_APP'"}},
    )
    return router


async def test_builtin_skills_seeded_immutable_and_togglable(
    client: AsyncClient, db_session: Any
) -> None:
    token, ws_id = await _setup(client, "builtin-skill@example.com")
    response = await client.get(f"/api/v1/workspaces/{ws_id}/skills", headers=bearer(token))
    assert response.status_code == 200, response.text
    skills = response.json()["data"]
    builtin = [item for item in skills if item["source_type"] == "builtin"]
    assert len(builtin) == 4
    assert {item["name"] for item in builtin} == BUILTIN_NAMES
    assert {item["id"] for item in builtin} == {
        item["id"] for item in skills[:4] if item["source_type"] == "builtin"
    }
    for item in builtin:
        assert item["is_enabled"] is True
        assert item["call_count"] == 0
        assert item["last_used_at"] is None
        assert len(item["content"]) > 200
        assert item["description"]
        assert BUILTIN_KEYS & set(item["tags"])

    # Repeated listing is idempotent (no duplicate seeding).
    again = await client.get(f"/api/v1/workspaces/{ws_id}/skills", headers=bearer(token))
    assert len([i for i in again.json()["data"] if i["source_type"] == "builtin"]) == 4

    target = builtin[0]
    denied_edit = await client.patch(
        f"/api/v1/workspaces/{ws_id}/skills/{target['id']}",
        json={"name": "被篡改的内置技能", "content": "hacked"},
        headers=bearer(token),
    )
    assert denied_edit.status_code == 400, denied_edit.text
    denied_delete = await client.delete(
        f"/api/v1/workspaces/{ws_id}/skills/{target['id']}", headers=bearer(token)
    )
    assert denied_delete.status_code == 400, denied_delete.text

    toggled = await client.patch(
        f"/api/v1/workspaces/{ws_id}/skills/{target['id']}",
        json={"is_enabled": False},
        headers=bearer(token),
    )
    assert toggled.status_code == 200, toggled.text
    assert toggled.json()["data"]["is_enabled"] is False
    assert toggled.json()["data"]["source_type"] == "builtin"

    # Duplicate-as-custom flow: create a manual copy, editable and deletable.
    copied = await client.post(
        f"/api/v1/workspaces/{ws_id}/skills",
        json={
            "name": f"{target['name']}（副本）",
            "description": target["description"],
            "content": target["content"],
            "tags": target["tags"],
            "is_enabled": True,
        },
        headers=bearer(token),
    )
    assert copied.status_code == 201, copied.text
    copy_data = copied.json()["data"]
    assert copy_data["source_type"] == "manual"
    edited_copy = await client.patch(
        f"/api/v1/workspaces/{ws_id}/skills/{copy_data['id']}",
        json={"content": f"{copy_data['content']}\n\n## 团队补充\n关注 GraphQL。"},
        headers=bearer(token),
    )
    assert edited_copy.status_code == 200
    deleted_copy = await client.delete(
        f"/api/v1/workspaces/{ws_id}/skills/{copy_data['id']}", headers=bearer(token)
    )
    assert deleted_copy.status_code == 200

    # Inherited engagement bindings exclude the disabled builtin skill.
    engagement = await client.post(
        f"/api/v1/workspaces/{ws_id}/engagements",
        json={"name": "Inherit Builtins", "operation_mode": "READ_ONLY"},
        headers=bearer(token),
    )
    assert engagement.status_code == 201, engagement.text
    bound_ids = set(engagement.json()["data"]["skill_ids"])
    expected_enabled = {item["id"] for item in builtin if item["id"] != target["id"]}
    assert bound_ids == expected_enabled

    auditor_token, _ = await create_user_and_join(
        client, token, ws_id, "builtin-skill-auditor@example.com", "SECURITY_AUDITOR"
    )
    assert (
        await client.patch(
            f"/api/v1/workspaces/{ws_id}/skills/{target['id']}",
            json={"is_enabled": True},
            headers=bearer(auditor_token),
        )
    ).status_code == 403

    actions = {
        row.action
        for row in (
            (
                await db_session.execute(
                    select(AuditLog).where(AuditLog.workspace_id == uuid.UUID(ws_id))
                )
            )
            .scalars()
            .all()
        )
    }
    assert "skill.updated" in actions


async def test_skill_call_count_and_last_used_at_aggregation(client: AsyncClient) -> None:
    token, ws_id = await _setup(client, "skill-stats@example.com")
    created = await client.post(
        f"/api/v1/workspaces/{ws_id}/skills",
        json={
            "name": "统计用技能",
            "description": "用于验证调用统计",
            "content": "STATS_SKILL_MARKER 按步骤执行。",
            "tags": ["stats"],
            "is_enabled": True,
        },
        headers=bearer(token),
    )
    assert created.status_code == 201, created.text
    skill = created.json()["data"]
    assert skill["call_count"] == 0
    assert skill["last_used_at"] is None

    async def _run_with_skill() -> None:
        engagement = (
            await client.post(
                f"/api/v1/workspaces/{ws_id}/engagements",
                json={
                    "name": "Stats Engagement",
                    "description": "Assess example.com",
                    "operation_mode": "READ_ONLY",
                    "skill_ids": [skill["id"]],
                },
                headers=bearer(token),
            )
        ).json()["data"]
        summary = await _build_orchestrator(_read_only_router()).run_engagement(
            uuid.UUID(engagement["id"])
        )
        assert summary.status == "COMPLETED", summary.final_summary

    await _run_with_skill()
    listed = (
        await client.get(f"/api/v1/workspaces/{ws_id}/skills", headers=bearer(token))
    ).json()["data"]
    by_id = {item["id"]: item for item in listed}
    updated = by_id[skill["id"]]
    # Multiple checkpoints in one engagement still count as one task load.
    assert updated["call_count"] == 1
    assert updated["last_used_at"] is not None
    first_used_at = updated["last_used_at"]
    for item in listed:
        if item["source_type"] == "builtin":
            assert item["call_count"] == 0
            assert item["last_used_at"] is None

    detail = await client.get(
        f"/api/v1/workspaces/{ws_id}/skills/{skill['id']}", headers=bearer(token)
    )
    assert detail.status_code == 200
    assert detail.json()["data"]["call_count"] == 1
    assert detail.json()["data"]["last_used_at"] == first_used_at

    await _run_with_skill()
    listed_again = (
        await client.get(f"/api/v1/workspaces/{ws_id}/skills", headers=bearer(token))
    ).json()["data"]
    updated_again = next(item for item in listed_again if item["id"] == skill["id"])
    assert updated_again["call_count"] == 2
    assert updated_again["last_used_at"] is not None

    # Another workspace has isolated statistics.
    other_token, _ = await register(client, "skill-stats-other@example.com")
    other_ws = await create_workspace(client, other_token, "Other Stats WS")
    other_skills = (
        await client.get(
            f"/api/v1/workspaces/{other_ws['id']}/skills", headers=bearer(other_token)
        )
    ).json()["data"]
    assert all(item["call_count"] == 0 for item in other_skills)
    assert all(item["last_used_at"] is None for item in other_skills)


SOP_MARKERS = (
    "阶段一",
    "阶段二",
    "阶段三",
    "阶段四",
    "起手探测",
    "线索分流",
    "止损收敛",
    "五段式",
    "Burp",
    "curl",
    "replay_http",
    "execute_tool",
    "argv",
    "报告输出对齐",
)
SOP_EXTRA_MARKERS: dict[str, tuple[str, ...]] = {
    "web-recon-baseline": ("SourceMap", "Swagger", "低价值水洞", "JS"),
    "api-authz-audit": ("IDOR", "BFLA", "角色矩阵", "JWT"),
    "vuln-verify-workflow": ("SQL 注入", "SSRF", "XXE", "铁证"),
    "sast-triage-guide": ("Sink", "污点", "误报"),
}


async def _builtin_rows(db_session: Any, workspace_id: str) -> list[Skill]:
    return list(
        (
            await db_session.execute(
                select(Skill).where(
                    Skill.workspace_id == uuid.UUID(workspace_id),
                    Skill.source_type == SkillSourceType.BUILTIN,
                    Skill.deleted_at.is_(None),
                )
            )
        )
        .scalars()
        .all()
    )


async def test_builtin_skills_content_is_phased_practical_sop(client: AsyncClient) -> None:
    token, ws_id = await _setup(client, "builtin-sop@example.com")
    listed = (
        await client.get(f"/api/v1/workspaces/{ws_id}/skills", headers=bearer(token))
    ).json()["data"]
    builtin = [item for item in listed if item["source_type"] == "builtin"]
    assert len(builtin) == 4

    by_key: dict[str, dict[str, Any]] = {}
    for item in builtin:
        keys = BUILTIN_KEYS & set(item["tags"])
        assert len(keys) == 1, item["tags"]
        key = next(iter(keys))
        by_key[key] = item
        assert "SOP" in item["description"], item["description"]
        assert item["content"] == BUILTIN_SKILLS_BY_KEY[key].content
        for marker in SOP_MARKERS:
            assert marker in item["content"], (key, marker)
        for marker in SOP_EXTRA_MARKERS[key]:
            assert marker in item["content"], (key, marker)
    assert set(by_key) == BUILTIN_KEYS


async def test_builtin_skills_sync_upgrades_existing_and_keeps_custom(
    client: AsyncClient, db_session: Any
) -> None:
    token, ws_id = await _setup(client, "builtin-sync@example.com")
    custom_content = "CUSTOM_SRC_HUNT_MARKER 用户自建内容，不可被内置同步覆盖。"
    custom = await client.post(
        f"/api/v1/workspaces/{ws_id}/skills",
        json={
            "name": "src-hunt",
            "description": "用户自定义 SRC 方法论",
            "content": custom_content,
            "tags": ["src-hunt", "自定义"],
            "is_enabled": True,
        },
        headers=bearer(token),
    )
    assert custom.status_code == 201, custom.text
    custom_id = custom.json()["data"]["id"]

    rows = await _builtin_rows(db_session, ws_id)
    assert len(rows) == 4
    original_ids: dict[str, str] = {}
    for row in rows:
        key = next(iter(BUILTIN_KEYS & set(row.tags or [])))
        original_ids[key] = str(row.id)
        row.content = "LEGACY_BUILTIN_CONTENT"
        row.description = "旧版描述"
        row.tags = [key]
    disabled_id = original_ids["web-recon-baseline"]
    disabled_row = next(row for row in rows if str(row.id) == disabled_id)
    disabled_row.is_enabled = False
    await db_session.commit()
    db_session.expire_all()

    # Listing skills runs ensure_builtin_skills and upgrades builtin rows in place.
    listed = (
        await client.get(f"/api/v1/workspaces/{ws_id}/skills", headers=bearer(token))
    ).json()["data"]
    builtin_after = [item for item in listed if item["source_type"] == "builtin"]
    assert len(builtin_after) == 4
    by_key = {
        next(iter(BUILTIN_KEYS & set(item["tags"]))): item for item in builtin_after
    }
    assert {key: item["id"] for key, item in by_key.items()} == original_ids
    for key, item in by_key.items():
        definition = BUILTIN_SKILLS_BY_KEY[key]
        assert item["content"] == definition.content
        assert item["description"] == definition.description
        assert list(definition.tags) == item["tags"]
    assert by_key["web-recon-baseline"]["is_enabled"] is False
    assert by_key["api-authz-audit"]["is_enabled"] is True

    custom_after = next(item for item in listed if item["id"] == custom_id)
    assert custom_after["source_type"] == "manual"
    assert custom_after["name"] == "src-hunt"
    assert custom_after["description"] == "用户自定义 SRC 方法论"
    assert custom_after["content"] == custom_content
    assert custom_after["tags"] == ["src-hunt", "自定义"]
    assert custom_after["is_enabled"] is True


async def test_startup_sync_upgrades_builtin_skills(
    client: AsyncClient, db_session: Any
) -> None:
    token, ws_id = await _setup(client, "builtin-startup@example.com")
    custom = await client.post(
        f"/api/v1/workspaces/{ws_id}/skills",
        json={
            "name": "src-hunt",
            "description": "用户自定义",
            "content": "CUSTOM_STARTUP_MARKER",
            "tags": ["src-hunt"],
            "is_enabled": True,
        },
        headers=bearer(token),
    )
    assert custom.status_code == 201, custom.text

    rows = await _builtin_rows(db_session, ws_id)
    stale_row = next(row for row in rows if "sast-triage-guide" in (row.tags or []))
    stale_id = str(stale_row.id)
    stale_row.content = "STALE_BEFORE_RESTART"
    stale_row.is_enabled = False
    await db_session.commit()
    db_session.expire_all()

    processed = await sync_builtin_skills_for_all_workspaces(get_sessionmaker())
    assert processed >= 1

    db_session.expire_all()
    refreshed = {str(row.id): row for row in await _builtin_rows(db_session, ws_id)}
    assert set(refreshed) == {str(row.id) for row in rows}
    upgraded = refreshed[stale_id]
    assert upgraded.content == BUILTIN_SKILLS_BY_KEY["sast-triage-guide"].content
    assert upgraded.is_enabled is False
    assert upgraded.description == BUILTIN_SKILLS_BY_KEY["sast-triage-guide"].description

    custom_row = await db_session.scalar(
        select(Skill).where(Skill.id == uuid.UUID(custom.json()["data"]["id"]))
    )
    assert custom_row is not None
    assert custom_row.source_type is SkillSourceType.MANUAL
    assert custom_row.content == "CUSTOM_STARTUP_MARKER"
    assert custom_row.is_enabled is True
