"""Orchestrator mixin: tool execution, verification, findings, memory and RAG."""

from __future__ import annotations

import hashlib
import json
import uuid
from typing import Any, cast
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
from app.domain.services.finding_service import upsert_asset, upsert_finding
from app.engine.custom_tools import render_command_template
from app.engine.memory import Embedder, MemoryService, format_experiences
from app.engine.orchestrator_types import OrchestratorConfig
from app.engine.runner_bridge import RunnerGateway, body_digest
from app.engine.state import CheckpointStateSnapshot
from app.engine.tools import ToolRegistry, ToolSpec
from app.events import (
    EVENT_FINDING_CONFIRMED,
    EVENT_FINDING_DISCOVERED,
    EventBus,
)
from app.playbook.compiler import compile_and_verify_playbook


class OrchestratorToolsMixin:
    _gateway: RunnerGateway
    _embedder: Embedder
    _config: OrchestratorConfig
    _tools: ToolRegistry
    _events: EventBus | None

    async def _execute_tool(
        self,
        engagement: Engagement,
        checkpoint_id: uuid.UUID | None,
        spec: ToolSpec,
        arguments: dict[str, Any],
    ) -> dict[str, Any]:
        timeout = min(spec.timeout_seconds, self._config.step_timeout_seconds)
        outcome: Any
        if spec.executor == "runner_replay_http":
            method = str(arguments.get("method") or "GET").upper()
            url = str(arguments.get("url") or "")
            headers_raw = arguments.get("headers")
            headers = (
                {str(k): str(v) for k, v in headers_raw.items()}
                if isinstance(headers_raw, dict)
                else None
            )
            body_value = arguments.get("body")
            body = (
                None
                if body_value is None
                else (
                    body_value
                    if isinstance(body_value, str)
                    else json.dumps(body_value, ensure_ascii=False)
                )
            )
            outcome = await self._gateway.replay_http(
                engagement_id=str(engagement.id),
                checkpoint_node_id=str(checkpoint_id) if checkpoint_id else None,
                method=method,
                url=url,
                headers=headers,
                body=body,
                timeout_seconds=timeout,
            )
            return cast(dict[str, Any], outcome.to_dict())
        if spec.executor == "runner_playbook":
            variables_raw = arguments.get("variables")
            variables = (
                {str(k): str(v) for k, v in variables_raw.items()}
                if isinstance(variables_raw, dict)
                else None
            )
            outcome = await self._gateway.execute_playbook(
                engagement_id=str(engagement.id),
                checkpoint_node_id=str(checkpoint_id) if checkpoint_id else None,
                playbook_yaml=str(arguments.get("playbook_yaml") or ""),
                variables=variables,
                timeout_seconds=timeout,
            )
            return {
                "verdict": outcome.verdict,
                "reason": outcome.reason,
                "status_code": 200 if outcome.verdict == "STILL_VULNERABLE" else 0,
                "blocked": False,
                "body": outcome.reason,
                "url": "",
            }
        if spec.executor == "runner_tool":
            outcome = await self._gateway.execute_tool(
                engagement_id=str(engagement.id),
                checkpoint_node_id=str(checkpoint_id) if checkpoint_id else None,
                tool_name=str(arguments.get("tool_name") or ""),
                arguments_json=str(arguments.get("arguments_json") or ""),
                timeout_seconds=timeout,
            )
            return {
                "status": outcome.status,
                "exit_code": outcome.exit_code,
                "status_code": 200 if outcome.status.endswith("SUCCEEDED") else 0,
                "blocked": False,
                "body": outcome.result_json or outcome.error_message,
                "url": "",
            }
        if spec.executor == "custom_tool":
            return await self._execute_custom_tool(
                engagement,
                spec,
                arguments,
                checkpoint_id=checkpoint_id,
                timeout=timeout,
            )
        if spec.handler is not None:
            value = await spec.handler(arguments)
            return {
                "status_code": 200,
                "blocked": False,
                "body": json.dumps(value, ensure_ascii=False, default=str)[:8000],
                "url": "",
            }
        return {"error": f"tool {spec.name!r} has no executor", "status_code": 0, "blocked": False}

    async def _execute_custom_tool(
        self,
        engagement: Engagement,
        spec: ToolSpec,
        arguments: dict[str, Any],
        *,
        checkpoint_id: uuid.UUID | None,
        timeout: float,
    ) -> dict[str, Any]:
        """Render a custom argv template and execute it inside the runner sandbox."""
        requires_active = bool(spec.metadata.get("requires_active_mode", True))
        mode = engagement.operation_mode.value
        if requires_active and mode != "ACTIVE_VERIFY":
            return {
                "status_code": 0,
                "blocked": True,
                "block_reason": "ACTIVE_MODE_REQUIRED",
                "error": f"custom tool {spec.name!r} requires ACTIVE_VERIFY mode",
                "body": "",
                "url": "",
            }
        template = str(spec.metadata.get("command_template") or "")
        schema = spec.metadata.get("parameters_schema")
        schema_dict = schema if isinstance(schema, dict) else {}
        argv = render_command_template(template, schema_dict, arguments)
        outcome = await self._gateway.execute_tool(
            engagement_id=str(engagement.id),
            checkpoint_node_id=str(checkpoint_id) if checkpoint_id else None,
            tool_name=argv[0],
            arguments_json=json.dumps({"args": argv[1:]}, ensure_ascii=False),
            timeout_seconds=timeout,
        )
        return {
            "status": outcome.status,
            "exit_code": outcome.exit_code,
            "status_code": 200 if outcome.status.endswith("SUCCEEDED") else 0,
            "blocked": False,
            "body": outcome.result_json or outcome.error_message,
            "url": "",
            "command": argv,
        }

    async def _record_endpoint(
        self,
        session: AsyncSession,
        engagement: Engagement,
        snapshot: CheckpointStateSnapshot,
        result: dict[str, Any],
    ) -> tuple[uuid.UUID, bool]:
        parsed = urlsplit(str(result.get("url") or ""))
        scheme = parsed.scheme or "http"
        host = parsed.hostname or "unknown"
        port = f":{parsed.port}" if parsed.port else ""
        identifier = f"{scheme}://{host}{port}"
        existing = await session.scalar(
            select(Asset.id).where(
                Asset.workspace_id == engagement.workspace_id,
                Asset.asset_type == AssetType.WEB_APP,
                Asset.identifier == identifier,
                Asset.deleted_at.is_(None),
            )
        )
        asset_id = await upsert_asset(
            session,
            workspace_id=engagement.workspace_id,
            asset_type=AssetType.WEB_APP,
            identifier=identifier,
            normalized_host=host,
            source=AssetSource.DISCOVERED,
            tech_stack=[],
            tags=["discovered", "orchestrator"],
            custom_attrs={"last_url": str(result.get("url") or "")},
            risk_score=0.0,
            port=parsed.port,
        )
        created = existing is None
        if created and str(asset_id) not in snapshot.discovered_endpoint_ids:
            snapshot.discovered_endpoint_ids.append(str(asset_id))
        return asset_id, created

    @staticmethod
    def _should_verify(spec: ToolSpec, result: dict[str, Any]) -> bool:
        if spec.executor == "runner_replay_http":
            status = int(result.get("status_code") or 0)
            return (
                not result.get("blocked", False)
                and 200 <= status < 300
                and bool(str(result.get("body") or "").strip())
            )
        if spec.executor == "runner_playbook":
            return result.get("verdict") == "STILL_VULNERABLE"
        if spec.executor == "runner_tool":
            return result.get("status") == "TASK_STATUS_SUCCEEDED" and bool(
                str(result.get("body") or "").strip()
            )
        return False

    @staticmethod
    def _summarize_result(result: dict[str, Any]) -> dict[str, Any]:
        body = str(result.get("body") or "")
        return {
            "status_code": result.get("status_code", 0),
            "blocked": bool(result.get("blocked", False)),
            "block_reason": result.get("block_reason", ""),
            "error": result.get("error", ""),
            "evidence_sha256": result.get("evidence_sha256"),
            "body_excerpt": body[:400],
            "body_length": len(body),
        }

    # -- verification / findings / memory / playbook ----------------------
    async def _apply_verification(
        self,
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
    ) -> tuple[bool, uuid.UUID | None]:
        confirmed = bool(verifier.get("confirmed"))
        raw_confidence = verifier.get("confidence")
        try:
            confidence = float(raw_confidence) if raw_confidence is not None else 1.0
        except (TypeError, ValueError):
            confidence = 0.0
        if not confirmed or confidence < self._config.confidence_threshold:
            return False, None

        url = str(result.get("url") or "")
        title = str(verifier.get("title") or f"Finding on {url or 'target'}")[:300]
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
        description = verifier.get("description_md")
        remediation = verifier.get("remediation_md")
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
            description_md=str(description) if description else None,
            remediation_md=str(remediation) if remediation else None,
            checkpoint_node_id=tool_checkpoint_id,
        )
        finding = await session.get(Finding, finding_id)
        if finding is None:
            return False, None

        evidence_sha = str(
            result.get("evidence_sha256") or body_digest(str(result.get("body") or ""))
        )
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
            header_map = (
                arguments.get("headers") if isinstance(arguments.get("headers"), dict) else {}
            )
            capsule = EvidenceCapsule(
                finding_id=finding.id,
                capsule_type=EvidenceCapsuleType.HTTP_TRAFFIC,
                s3_object_key=f"runner://{evidence_sha}",
                sha256_checksum=evidence_sha,
                summary_meta={
                    "request": {
                        "method": str(arguments.get("method") or "GET").upper(),
                        "url": url,
                        "headers": header_map,
                        "body": arguments.get("body") or "",
                    },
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

        events = self._events
        newly_confirmed = finding.status is FindingStatus.CONFIRMED and not already_confirmed
        if newly_confirmed:
            tech: list[str] = []
            if target_asset_id is not None:
                asset = await session.get(Asset, target_asset_id)
                if asset is not None:
                    tech = list(asset.tech_stack or [])
            memory_service = MemoryService(session, self._embedder)
            await memory_service.store_finding_memory(
                finding=finding,
                workspace_id=engagement.workspace_id,
                tech_fingerprints=tech,
                extra_notes=human_note or None,
            )
            await compile_and_verify_playbook(
                session,
                finding=finding,
                gateway=self._gateway,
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

    async def _retrieve_experiences(
        self,
        session: AsyncSession,
        engagement: Engagement,
        snapshot: CheckpointStateSnapshot,
    ) -> str:
        query_parts = [snapshot.working_memory_summary, *snapshot.active_goals]
        query = " ".join(part for part in query_parts if part).strip() or engagement.name
        tech: list[str] = []
        if snapshot.discovered_endpoint_ids:
            ids: list[uuid.UUID] = []
            for value in snapshot.discovered_endpoint_ids:
                try:
                    ids.append(uuid.UUID(value))
                except ValueError:
                    continue
            if ids:
                assets = (
                    (await session.execute(select(Asset).where(Asset.id.in_(ids)))).scalars().all()
                )
                for asset in assets:
                    for item in asset.tech_stack or []:
                        if item not in tech:
                            tech.append(str(item))
        service = MemoryService(session, self._embedder)
        memories = await service.retrieve(
            workspace_id=engagement.workspace_id,
            query=query,
            tech_fingerprints=tech or None,
            top_k=5,
            threshold=0.78,
        )
        return format_experiences(memories)

    # -- terminal paths ----------------------------------------------------
