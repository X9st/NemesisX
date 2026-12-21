"""Finding retests: 0-token deterministic playbook with AI adaptive fallback."""

from __future__ import annotations

import json
import logging
import uuid
from dataclasses import dataclass
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import (
    EvidenceCapsuleType,
    FindingStatus,
    RetestExecutionMode,
    RetestResult,
)
from app.domain.models.finding import EvidenceCapsule, Finding, Playbook, RetestRun
from app.engine.llm_router import ModelRouter
from app.engine.roles import VerifierRole
from app.engine.runner_bridge import ReplayOutcome, RunnerGateway
from app.playbook.compiler import build_playbook_variables

logger = logging.getLogger(__name__)

RetestMode = Literal["auto", "deterministic", "ai"]

_AI_TOOL = "retest_replay"


@dataclass(slots=True)
class RetestOutcome:
    """Result of one retest request (possibly deterministic + AI attempts)."""

    retest: RetestRun
    reason: str
    replay: ReplayOutcome | None
    finding_status: FindingStatus
    deterministic_result: RetestResult | None = None
    ai_result: RetestResult | None = None


def _map_verdict(verdict: str) -> RetestResult:
    try:
        return RetestResult(verdict)
    except ValueError:
        return RetestResult.INCONCLUSIVE


def _to_float(value: Any, default: float = 0.0) -> float:
    if isinstance(value, bool):
        return default
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            return default
    return default


async def _latest_capsule(session: AsyncSession, finding: Finding) -> EvidenceCapsule | None:
    capsule: EvidenceCapsule | None = await session.scalar(
        select(EvidenceCapsule)
        .where(
            EvidenceCapsule.finding_id == finding.id,
            EvidenceCapsule.capsule_type == EvidenceCapsuleType.HTTP_TRAFFIC,
        )
        .order_by(EvidenceCapsule.created_at.desc(), EvidenceCapsule.id.desc())
        .limit(1)
    )
    return capsule


def _request_from_capsule(
    capsule: EvidenceCapsule,
) -> tuple[str, str, dict[str, str], str] | None:
    meta = capsule.summary_meta if isinstance(capsule.summary_meta, dict) else {}
    request = meta.get("request")
    if not isinstance(request, dict):
        return None
    url = str(request.get("url") or "").strip()
    if not url:
        return None
    method = str(request.get("method") or "GET").upper()
    raw_headers = request.get("headers")
    headers = (
        {str(k): str(v) for k, v in raw_headers.items()}
        if isinstance(raw_headers, dict)
        else {}
    )
    raw_body = request.get("body")
    if raw_body is None:
        body = ""
    elif isinstance(raw_body, str):
        body = raw_body
    else:
        body = json.dumps(raw_body, ensure_ascii=False)
    return method, url, headers, body


async def _load_playbook(session: AsyncSession, finding: Finding) -> Playbook | None:
    playbook: Playbook | None = await session.scalar(
        select(Playbook).where(
            Playbook.finding_id == finding.id, Playbook.deleted_at.is_(None)
        )
    )
    return playbook


def _record_run(
    session: AsyncSession,
    *,
    finding: Finding,
    playbook_id: uuid.UUID | None,
    execution_mode: RetestExecutionMode,
    result: RetestResult,
    token_cost: int,
    evidence_capsule_id: uuid.UUID | None,
    triggered_by_user_id: uuid.UUID | None,
) -> RetestRun:
    run = RetestRun(
        finding_id=finding.id,
        playbook_id=playbook_id,
        execution_mode=execution_mode,
        result=result,
        token_cost=token_cost,
        evidence_capsule_id=evidence_capsule_id,
        triggered_by_user_id=triggered_by_user_id,
    )
    session.add(run)
    return run


async def _deterministic_attempt(
    session: AsyncSession,
    *,
    finding: Finding,
    playbook: Playbook,
    gateway: RunnerGateway | None,
    timeout_seconds: float,
) -> tuple[RetestResult, str]:
    if gateway is None:
        return RetestResult.ERROR, "no runner gateway available"
    variables = await build_playbook_variables(session, finding)
    try:
        outcome = await gateway.execute_playbook(
            engagement_id=str(finding.engagement_id),
            checkpoint_node_id=None,
            playbook_yaml=playbook.script_content,
            variables=variables,
            timeout_seconds=timeout_seconds,
        )
    except Exception as exc:  # runner offline / timeout / gateway error
        logger.info("deterministic retest failed for finding %s: %s", finding.id, exc)
        return RetestResult.ERROR, f"playbook execution failed: {exc}"
    return _map_verdict(outcome.verdict), outcome.reason


async def _ai_attempt(
    session: AsyncSession,
    *,
    finding: Finding,
    gateway: RunnerGateway | None,
    router: ModelRouter,
    timeout_seconds: float,
    deterministic_hint: str,
) -> tuple[RetestResult, str, int, ReplayOutcome | None, uuid.UUID | None]:
    capsule = await _latest_capsule(session, finding)
    if capsule is None:
        return RetestResult.INCONCLUSIVE, "no HTTP evidence capsule for AI fallback", 0, None, None
    parsed = _request_from_capsule(capsule)
    if parsed is None:
        return (
            RetestResult.INCONCLUSIVE,
            "evidence capsule has no replayable HTTP request",
            0,
            None,
            capsule.id,
        )
    method, url, headers, body = parsed
    if gateway is None:
        return (
            RetestResult.ERROR,
            "no runner gateway available for AI fallback",
            0,
            None,
            capsule.id,
        )
    try:
        replay = await gateway.replay_http(
            engagement_id=str(finding.engagement_id),
            checkpoint_node_id=None,
            method=method,
            url=url,
            headers=headers,
            body=body or None,
            timeout_seconds=min(timeout_seconds, 30.0),
        )
    except Exception as exc:
        return (
            RetestResult.ERROR,
            f"AI fallback replay failed: {exc}",
            0,
            None,
            capsule.id,
        )
    if replay.blocked:
        return (
            RetestResult.INCONCLUSIVE,
            f"AI fallback replay blocked by safety gateway: {replay.block_reason}",
            0,
            replay,
            capsule.id,
        )

    evidence_capsule_id = capsule.id
    if replay.evidence_sha256:
        matched = await session.scalar(
            select(EvidenceCapsule.id).where(
                EvidenceCapsule.finding_id == finding.id,
                EvidenceCapsule.sha256_checksum == replay.evidence_sha256,
            )
        )
        if isinstance(matched, uuid.UUID):
            evidence_capsule_id = matched

    notes = (
        f"Retest replay for finding '{finding.title}' ({finding.vuln_class}, "
        f"status={finding.status.value}). deterministic_verdict={deterministic_hint}."
    )
    try:
        role_result = await VerifierRole(router).verify(
            engagement_id=finding.engagement_id,
            workspace_id=finding.workspace_id,
            observations={
                "tool": _AI_TOOL,
                "url": replay.url or url,
                "method": method,
                "headers": headers,
                "request_body": body,
                "status_code": replay.status_code,
                "blocked": replay.blocked,
                "evidence_sha256": replay.evidence_sha256,
                "body_excerpt": replay.body[:2000],
                "notes": notes,
            },
        )
    except Exception as exc:  # LLM unavailable / malformed reply
        logger.info("AI retest verifier failed for finding %s: %s", finding.id, exc)
        return (
            RetestResult.ERROR,
            f"AI fallback verification failed: {exc}",
            0,
            replay,
            evidence_capsule_id,
        )

    payload = role_result.payload
    confirmed = bool(payload.get("confirmed"))
    confidence = _to_float(payload.get("confidence"), 0.0)
    token_cost = role_result.response.usage.total_tokens
    if confirmed and confidence >= 0.5:
        result = RetestResult.STILL_VULNERABLE
    elif not confirmed and confidence >= 0.6:
        result = RetestResult.FIXED
    else:
        result = RetestResult.INCONCLUSIVE
    raw_reason = payload.get("reason")
    if isinstance(raw_reason, str) and raw_reason.strip():
        reason = raw_reason.strip()[:400]
    elif confirmed:
        title = str(payload.get("title") or "vulnerability still reproducible")
        reason = f"AI verifier confirmed ({confidence:.2f}): {title}"[:400]
    else:
        detail = str(payload.get("description_md") or "not confirmed by AI verifier")
        reason = f"AI verifier not confirmed ({confidence:.2f}): {detail}"[:400]
    return result, reason, token_cost, replay, evidence_capsule_id


def _apply_finding_status(finding: Finding, result: RetestResult) -> FindingStatus:
    if result is RetestResult.FIXED:
        if finding.status in {
            FindingStatus.CONFIRMED,
            FindingStatus.REMEDIATING,
            FindingStatus.REOPENED,
        }:
            finding.status = FindingStatus.FIXED
    elif result is RetestResult.STILL_VULNERABLE:
        if finding.status is FindingStatus.TRIAGING:
            finding.status = FindingStatus.CONFIRMED
        elif finding.status in {
            FindingStatus.FIXED,
            FindingStatus.REMEDIATING,
            FindingStatus.RISK_ACCEPTED,
            FindingStatus.FALSE_POSITIVE,
        }:
            finding.status = FindingStatus.REOPENED
    return finding.status


async def execute_retest(
    session: AsyncSession,
    *,
    finding: Finding,
    gateway: RunnerGateway | None,
    router: ModelRouter,
    triggered_by_user_id: uuid.UUID | None = None,
    mode: RetestMode = "auto",
    timeout_seconds: float = 60.0,
) -> RetestOutcome:
    """Run a deterministic playbook retest and optionally the AI fallback.

    ``auto`` tries the 0-token playbook first and only invokes the AI verifier
    when the playbook is missing or returns INCONCLUSIVE/ERROR.
    """
    if mode not in ("auto", "deterministic", "ai"):
        raise ValueError(f"unsupported retest mode: {mode!r}")
    playbook = await _load_playbook(session, finding)
    playbook_id = playbook.id if playbook is not None else None
    playbook_obj = playbook

    deterministic_result: RetestResult | None = None
    deterministic_reason = ""
    if mode in ("auto", "deterministic"):
        if playbook_obj is not None:
            deterministic_result, deterministic_reason = await _deterministic_attempt(
                session,
                finding=finding,
                playbook=playbook_obj,
                gateway=gateway,
                timeout_seconds=timeout_seconds,
            )
        else:
            deterministic_result = RetestResult.INCONCLUSIVE
            deterministic_reason = "no compiled playbook for this finding"
        det_run = _record_run(
            session,
            finding=finding,
            playbook_id=playbook_id,
            execution_mode=RetestExecutionMode.DETERMINISTIC_PLAYBOOK,
            result=deterministic_result,
            token_cost=0,
            evidence_capsule_id=None,
            triggered_by_user_id=triggered_by_user_id,
        )
        await session.flush()
        if playbook_obj is not None:
            playbook_obj.last_run_status = deterministic_result
        deterministic_done = (
            deterministic_result in (RetestResult.STILL_VULNERABLE, RetestResult.FIXED)
            or mode == "deterministic"
        )
        if deterministic_done:
            status = _apply_finding_status(finding, deterministic_result)
            await session.flush()
            await session.refresh(det_run)
            return RetestOutcome(
                retest=det_run,
                reason=deterministic_reason,
                replay=None,
                finding_status=status,
                deterministic_result=deterministic_result,
            )

    # AI adaptive fallback path (mode == "ai", or auto after an inconclusive run).
    det_hint = deterministic_result.value if deterministic_result is not None else "not_run"
    ai_result, ai_reason, token_cost, replay, capsule_id = await _ai_attempt(
        session,
        finding=finding,
        gateway=gateway,
        router=router,
        timeout_seconds=timeout_seconds,
        deterministic_hint=det_hint,
    )
    ai_run = _record_run(
        session,
        finding=finding,
        playbook_id=playbook_id,
        execution_mode=RetestExecutionMode.AI_ADAPTIVE_FALLBACK,
        result=ai_result,
        token_cost=token_cost,
        evidence_capsule_id=capsule_id,
        triggered_by_user_id=triggered_by_user_id,
    )
    await session.flush()
    status = _apply_finding_status(finding, ai_result)
    await session.flush()
    await session.refresh(ai_run)
    return RetestOutcome(
        retest=ai_run,
        reason=ai_reason,
        replay=replay,
        finding_status=status,
        deterministic_result=deterministic_result,
        ai_result=ai_result,
    )
