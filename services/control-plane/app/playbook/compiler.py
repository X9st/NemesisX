"""PoC-to-Playbook compiler: CONFIRMED finding -> NemesisX YAML + 0-token self-check."""

from __future__ import annotations

import logging
import re
import uuid
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

import yaml
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import (
    EvidenceCapsuleType,
    PlaybookFormat,
    RetestExecutionMode,
    RetestResult,
)
from app.domain.models.finding import EvidenceCapsule, Finding, Playbook, RetestRun
from app.engine.runner_bridge import RunnerGateway

logger = logging.getLogger(__name__)

_SLUG_RE = re.compile(r"[^a-z0-9]+")
_SENSITIVE_HEADERS = {"authorization", "cookie", "x-api-key", "proxy-authorization"}


@dataclass(slots=True)
class CompileOutcome:
    playbook_id: uuid.UUID
    script_content: str
    verdict: str
    is_verified: bool
    retest_run_id: uuid.UUID | None = None
    reason: str = ""
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class _PlaybookInputs:
    method: str
    url: str
    headers: dict[str, str]
    body: str
    assertions: list[dict[str, Any]]
    variables: dict[str, str]
    target_base_url: str


async def _load_playbook_inputs(session: AsyncSession, finding: Finding) -> _PlaybookInputs:
    capsules = (
        (
            await session.execute(
                select(EvidenceCapsule)
                .where(
                    EvidenceCapsule.finding_id == finding.id,
                    EvidenceCapsule.capsule_type == EvidenceCapsuleType.HTTP_TRAFFIC,
                )
                .order_by(EvidenceCapsule.created_at.desc())
            )
        )
        .scalars()
        .all()
    )
    method = "GET"
    url = "{{base_url}}/"
    headers: dict[str, str] = {}
    body = ""
    assertions: list[dict[str, Any]] = []
    variables: dict[str, str] = {}
    base_url = "http://target.invalid"

    for capsule in capsules:
        meta = capsule.summary_meta or {}
        request = meta.get("request") if isinstance(meta, dict) else None
        if not isinstance(request, dict):
            continue
        method = str(request.get("method") or "GET").upper()
        raw_url = str(request.get("url") or "")
        if not raw_url:
            continue
        parsed = urlsplit(raw_url)
        if parsed.scheme and parsed.netloc:
            base_url = f"{parsed.scheme}://{parsed.netloc}"
            path = parsed.path or "/"
            if parsed.query:
                path = f"{path}?{parsed.query}"
            url = "{{base_url}}" + path
        else:
            url = raw_url if raw_url.startswith("{{") else "{{base_url}}" + raw_url
        req_headers = request.get("headers")
        if isinstance(req_headers, dict):
            for key, value in req_headers.items():
                key_text = str(key)
                if key_text.lower() in {"host", "content-length"}:
                    continue
                if key_text.lower() in _SENSITIVE_HEADERS:
                    headers[key_text] = "{{vault." + key_text.lower() + "}}"
                else:
                    headers[key_text] = str(value)
        body = str(request.get("body") or "")
        meta_assertions = meta.get("assertions")
        if isinstance(meta_assertions, dict):
            status_value = meta_assertions.get("status_code", 200)
            if isinstance(status_value, int) and not isinstance(status_value, bool):
                assertions.append({"status_code": status_value})
            jsonpath_exists = meta_assertions.get("jsonpath_exists")
            if isinstance(jsonpath_exists, str) and jsonpath_exists:
                assertions.append({"jsonpath_exists": jsonpath_exists})
            body_not_contains = meta_assertions.get("body_not_contains")
            if isinstance(body_not_contains, str) and body_not_contains:
                assertions.append({"body_not_contains": body_not_contains})
        meta_variables = meta.get("variables")
        if isinstance(meta_variables, dict):
            variables.update({str(k): str(v) for k, v in meta_variables.items()})
        meta_base = meta.get("target_base_url")
        if isinstance(meta_base, str) and meta_base:
            base_url = meta_base
        break

    if not assertions:
        assertions = [{"status_code": 200}]
    return _PlaybookInputs(
        method=method,
        url=url,
        headers=headers,
        body=body,
        assertions=assertions,
        variables=variables,
        target_base_url=base_url,
    )


def _playbook_id(finding: Finding) -> str:
    slug = _SLUG_RE.sub("-", f"{finding.vuln_class}-{finding.title}".lower()).strip("-")
    slug = slug[:40] or "finding"
    return f"pb-{slug}-{str(finding.id)[:8]}"


def _render_yaml(finding: Finding, inputs: _PlaybookInputs) -> str:
    step: dict[str, Any] = {
        "id": "verify_core",
        "request": {
            "method": inputs.method,
            "url": inputs.url,
            "headers": inputs.headers,
            "body": inputs.body,
        },
        "assert": inputs.assertions,
    }
    document: dict[str, Any] = {
        "version": "1.0",
        "id": _playbook_id(finding),
        "name": finding.title,
        "severity": finding.severity.value,
        "variables": {"base_url": "{{target.base_url}}"},
        "steps": [step],
    }
    return str(
        yaml.safe_dump(document, sort_keys=False, allow_unicode=True, default_flow_style=False)
    )


async def _upsert_playbook(
    session: AsyncSession, *, finding: Finding, script_content: str
) -> uuid.UUID:
    insert_stmt = pg_insert(Playbook).values(
        workspace_id=finding.workspace_id,
        finding_id=finding.id,
        format=PlaybookFormat.NEMESIS_YAML,
        script_content=script_content,
        version=1,
        is_verified=False,
        last_run_status=None,
    )
    stmt = insert_stmt.on_conflict_do_update(
        constraint="uq_playbooks_finding_id",
        set_={
            "script_content": insert_stmt.excluded.script_content,
            "format": insert_stmt.excluded.format,
            "version": Playbook.version + 1,
            "is_verified": False,
            "last_run_status": None,
            "updated_at": func.now(),
            "deleted_at": None,
        },
    ).returning(Playbook.id)
    result = await session.execute(stmt)
    playbook_id: uuid.UUID = result.scalar_one()
    return playbook_id


async def build_playbook_variables(
    session: AsyncSession, finding: Finding
) -> dict[str, str]:
    """Build the playbook variable map (target base URL + vault/source vars)."""
    inputs = await _load_playbook_inputs(session, finding)
    variables: dict[str, str] = {"target.base_url": inputs.target_base_url}
    for key, value in inputs.variables.items():
        if key.startswith(("target.", "vault.")):
            variables[key] = value
        else:
            variables[f"vault.{key}"] = value
    return variables


async def compile_and_verify_playbook(
    session: AsyncSession,
    *,
    finding: Finding,
    gateway: RunnerGateway | None = None,
    triggered_by_user_id: uuid.UUID | None = None,
    timeout_seconds: float = 120.0,
    checkpoint_node_id: str | None = None,
) -> CompileOutcome:
    """Compile a finding's evidence into YAML, persist it and run one 0-token self-check."""
    inputs = await _load_playbook_inputs(session, finding)
    script_content = _render_yaml(finding, inputs)
    playbook_id = await _upsert_playbook(session, finding=finding, script_content=script_content)

    verdict = RetestResult.INCONCLUSIVE.value
    reason = "no runner gateway available for self-check"
    variables = await build_playbook_variables(session, finding)

    if gateway is not None:
        try:
            outcome = await gateway.execute_playbook(
                engagement_id=str(finding.engagement_id),
                checkpoint_node_id=checkpoint_node_id,
                playbook_yaml=script_content,
                variables=variables,
                timeout_seconds=timeout_seconds,
            )
            verdict = outcome.verdict or RetestResult.INCONCLUSIVE.value
            reason = outcome.reason
        except Exception as exc:  # runner unavailable / timeout / gateway error
            logger.warning("playbook self-check failed: %s", exc)
            verdict = RetestResult.INCONCLUSIVE.value
            reason = f"self-check failed: {exc}"

    try:
        result_enum = RetestResult(verdict)
    except ValueError:
        result_enum = RetestResult.INCONCLUSIVE
        verdict = result_enum.value
    is_verified = result_enum is RetestResult.STILL_VULNERABLE

    playbook = await session.get(Playbook, playbook_id)
    if playbook is not None:
        playbook.is_verified = is_verified
        playbook.last_run_status = result_enum
    retest = RetestRun(
        finding_id=finding.id,
        playbook_id=playbook_id,
        execution_mode=RetestExecutionMode.DETERMINISTIC_PLAYBOOK,
        result=result_enum,
        token_cost=0,
        triggered_by_user_id=triggered_by_user_id,
    )
    session.add(retest)
    await session.flush()
    return CompileOutcome(
        playbook_id=playbook_id,
        script_content=script_content,
        verdict=verdict,
        is_verified=is_verified,
        retest_run_id=retest.id,
        reason=reason,
        extra={"variables": variables},
    )
