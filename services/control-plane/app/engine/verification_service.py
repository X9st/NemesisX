"""Finding verification, report persistence and experience-memory distillation."""

from __future__ import annotations

import hashlib
import uuid
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import (
    AssetSource,
    AssetType,
    CheckpointNodeType,
    EvidenceCapsuleType,
    FindingStatus,
    Severity,
)
from app.domain.models.asset import Asset
from app.domain.models.engagement import CheckpointNode, Engagement
from app.domain.models.finding import EvidenceCapsule, Finding
from app.domain.services.finding_report import (
    build_report_bundle_from_verifier,
    extract_request_payload,
)
from app.domain.services.finding_service import upsert_asset, upsert_finding
from app.engine.memory import Embedder, MemoryService
from app.engine.orchestrator_types import OrchestratorConfig
from app.engine.runner_bridge import RunnerGateway, body_digest
from app.engine.state import CheckpointStateSnapshot
from app.events import (
    EVENT_FINDING_CONFIRMED,
    EVENT_FINDING_DISCOVERED,
    EventBus,
)
from app.infra.evidence_store import evidence_object_key as build_evidence_object_key
from app.playbook.compiler import compile_and_verify_playbook

__all__ = ["apply_verification"]


async def apply_verification(
    session: AsyncSession,
    engagement: Engagement,
    snapshot: CheckpointStateSnapshot,
    tool_checkpoint_id: uuid.UUID,
    branch_name: str,
    result: dict[str, Any],
    arguments: dict[str, Any],
    verifier: dict[str, Any],
    asset_id: uuid.UUID | None,
    human_note: str,
    *,
    config: OrchestratorConfig,
    gateway: RunnerGateway,
    embedder: Embedder,
    events: EventBus | None,
) -> tuple[bool, uuid.UUID | None]:
    confirmed = bool(verifier.get("confirmed"))
    raw_confidence = verifier.get("confidence")
    try:
        confidence = float(raw_confidence) if raw_confidence is not None else 1.0
    except (TypeError, ValueError):
        confidence = 0.0
    if not confirmed or confidence < config.confidence_threshold:
        return False, None

    vuln_class = str(verifier.get("vuln_class") or "UNCLASSIFIED")[:80]
    try:
        severity = Severity(str(verifier.get("severity") or "MEDIUM").upper())
    except ValueError:
        severity = Severity.MEDIUM
    raw_cvss = verifier.get("cvss_score")
    try:
        cvss = float(raw_cvss) if raw_cvss is not None else None
    except (TypeError, ValueError):
        cvss = None
    request_payload = extract_request_payload(result, arguments)
    url, bundle = build_report_bundle_from_verifier(
        verifier,
        vuln_class=vuln_class,
        severity=severity.value,
        result=result,
        arguments=arguments,
    )
    title = bundle.title
    description_md = bundle.report_md
    remediation_md = bundle.remediation_md
    fingerprint = hashlib.sha256(f"{vuln_class}|{url}|{title}".encode()).hexdigest()

    target_asset_id = asset_id
    if target_asset_id is None:
        parsed = urlsplit(url)
        host = parsed.hostname or "unknown"
        target_asset_id = await upsert_asset(
            session,
            workspace_id=engagement.workspace_id,
            asset_type=AssetType.WEB_APP,
            identifier=f"{parsed.scheme or 'http'}://{host}",
            normalized_host=host,
            source=AssetSource.DISCOVERED,
            tags=["discovered", "orchestrator"],
        )

    existing = await session.scalar(
        select(Finding).where(
            Finding.workspace_id == engagement.workspace_id,
            Finding.fingerprint == fingerprint,
        )
    )
    already_confirmed = existing is not None and existing.status is FindingStatus.CONFIRMED
    new_status = FindingStatus.CONFIRMED if confidence >= 0.8 else FindingStatus.TRIAGING
    finding_id = await upsert_finding(
        session,
        workspace_id=engagement.workspace_id,
        engagement_id=engagement.id,
        asset_id=target_asset_id,
        fingerprint=fingerprint,
        title=title,
        vuln_class=vuln_class,
        severity=severity,
        cvss_score=cvss,
        status=new_status,
        description_md=description_md,
        remediation_md=remediation_md,
        checkpoint_node_id=tool_checkpoint_id,
    )
    finding = await session.get(Finding, finding_id)
    if finding is None:
        return False, None

    evidence_sha = str(
        result.get("evidence_sha256") or body_digest(str(result.get("body") or ""))
    )
    evidence_key = str(result.get("evidence_object_key") or "").strip()
    if not evidence_key:
        lookup = getattr(gateway, "evidence_object_key", None)
        if callable(lookup):
            try:
                resolved = await lookup(engagement_id=str(engagement.id), sha256=evidence_sha)
            except Exception:
                resolved = None
            if isinstance(resolved, str) and resolved.strip():
                evidence_key = resolved.strip()
    if not evidence_key:
        evidence_key = build_evidence_object_key(str(engagement.id), evidence_sha)
    capsule = await session.scalar(
        select(EvidenceCapsule).where(
            EvidenceCapsule.finding_id == finding.id,
            EvidenceCapsule.sha256_checksum == evidence_sha,
        )
    )
    if capsule is None:
        assertions: dict[str, Any] = {
            "status_code": int(result.get("status_code") or 200),
            "body_not_contains": "Access Denied",
        }
        verifier_assertions = verifier.get("assertions")
        if isinstance(verifier_assertions, dict):
            assertions.update(verifier_assertions)
        raw_headers = arguments.get("headers")
        header_map: dict[str, Any] = (
            raw_headers if isinstance(raw_headers, dict) else {}
        )
        stored_request = request_payload or {
            "method": str(arguments.get("method") or "GET").upper(),
            "url": url,
            "headers": {str(k): str(v) for k, v in header_map.items()},
            "body": arguments.get("body") or "",
        }
        capsule = EvidenceCapsule(
            finding_id=finding.id,
            capsule_type=EvidenceCapsuleType.HTTP_TRAFFIC,
            s3_object_key=evidence_key,
            sha256_checksum=evidence_sha,
            summary_meta={
                "request": {
                    "method": stored_request["method"],
                    "url": stored_request["url"],
                    "headers": stored_request["headers"],
                    "body": stored_request["body"],
                },
                "status_code": int(result.get("status_code") or 0),
                "evidence_sha256": evidence_sha,
                "assertions": assertions,
                "target_base_url": f"{urlsplit(url).scheme}://{urlsplit(url).netloc}"
                if url
                else "",
                "branch": branch_name,
            },
        )
        session.add(capsule)
        await session.flush()

    finding_node = CheckpointNode(
        engagement_id=engagement.id,
        parent_id=tool_checkpoint_id,
        branch_name=branch_name,
        node_type=CheckpointNodeType.FINDING_DISCOVERY,
        state_snapshot=snapshot.model_dump(mode="json"),
        payload={
            "finding_id": str(finding.id),
            "title": finding.title,
            "vuln_class": finding.vuln_class,
            "severity": finding.severity.value,
            "status": finding.status.value,
            "fingerprint": fingerprint,
            "evidence_sha256": evidence_sha,
        },
    )
    session.add(finding_node)
    await session.flush()

    events = events
    newly_confirmed = finding.status is FindingStatus.CONFIRMED and not already_confirmed
    if newly_confirmed:
        tech: list[str] = []
        if target_asset_id is not None:
            asset = await session.get(Asset, target_asset_id)
            if asset is not None:
                tech = list(asset.tech_stack or [])
        memory_service = MemoryService(session, embedder)
        await memory_service.store_finding_memory(
            finding=finding,
            workspace_id=engagement.workspace_id,
            tech_fingerprints=tech,
            extra_notes=human_note or None,
        )
        await compile_and_verify_playbook(
            session,
            finding=finding,
            gateway=gateway,
            checkpoint_node_id=str(tool_checkpoint_id),
        )
        await session.flush()

    if events is not None:
        base_payload: dict[str, Any] = {
            "finding_id": str(finding.id),
            "title": finding.title,
            "vuln_class": finding.vuln_class,
            "severity": finding.severity.value,
            "status": finding.status.value,
            "engagement_id": str(engagement.id),
            "asset_id": str(target_asset_id),
            "checkpoint_node_id": str(finding_node.id),
            "branch": branch_name,
        }
        await events.publish(
            str(engagement.id),
            EVENT_FINDING_DISCOVERED,
            base_payload,
            workspace_id=str(engagement.workspace_id),
        )
        if newly_confirmed:
            await events.publish(
                str(engagement.id),
                EVENT_FINDING_CONFIRMED,
                {**base_payload, "confirmed_by_user_id": None},
                workspace_id=str(engagement.workspace_id),
            )
    return True, finding_node.id
