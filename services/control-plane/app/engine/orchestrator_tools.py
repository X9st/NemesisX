"""Orchestrator mixin: tool execution, verification, findings, memory and RAG."""

from __future__ import annotations

import json
import uuid
from typing import Any, cast
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import (
    AssetSource,
    AssetType,
)
from app.domain.models.asset import Asset
from app.domain.models.engagement import Engagement
from app.domain.services.finding_service import upsert_asset
from app.engine.custom_tools import render_command_template
from app.engine.http_evidence import extract_http_evidence
from app.engine.memory import Embedder, MemoryService, format_experiences
from app.engine.orchestrator_types import OrchestratorConfig
from app.engine.runner_bridge import RunnerGateway
from app.engine.session_state import merge_outbound_headers
from app.engine.state import MAX_WORKING_MEMORY_CHARS, CheckpointStateSnapshot
from app.engine.tool_args import validate_tool_arguments_json
from app.engine.tools import ToolRegistry, ToolSpec
from app.engine.verification_service import apply_verification
from app.events import (
    EventBus,
)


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
        *,
        snapshot: CheckpointStateSnapshot | None = None,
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
            if snapshot is not None:
                merged = merge_outbound_headers(
                    url,
                    headers,
                    auth_context=snapshot.auth_context,
                    session_state=snapshot.session_state,
                )
                if merged:
                    headers = merged
                    arguments["headers"] = merged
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
            tool_name = str(arguments.get("tool_name") or "").strip()
            if not tool_name:
                return {
                    "error": "execute_tool 需要 tool_name（如 curl / ffuf）。",
                    "status_code": 0,
                    "blocked": False,
                    "body": "",
                    "url": "",
                }
            normalized_args, arg_error = validate_tool_arguments_json(
                tool_name, arguments.get("arguments_json")
            )
            if arg_error is not None or normalized_args is None:
                return {
                    "error": arg_error or "arguments_json 校验失败",
                    "hint": arg_error or "",
                    "status_code": 0,
                    "blocked": False,
                    "body": arg_error or "",
                    "url": "",
                }
            outcome = await self._gateway.execute_tool(
                engagement_id=str(engagement.id),
                checkpoint_node_id=str(checkpoint_id) if checkpoint_id else None,
                tool_name=tool_name,
                arguments_json=normalized_args,
                timeout_seconds=timeout,
            )
            output_text = outcome.result_json or outcome.error_message
            if outcome.result_json:
                try:
                    parsed = json.loads(outcome.result_json)
                except json.JSONDecodeError:
                    parsed = None
                if isinstance(parsed, dict):
                    parts = [
                        str(parsed.get(key) or "").strip()
                        for key in ("stdout", "stderr")
                        if str(parsed.get(key) or "").strip()
                    ]
                    if parts:
                        output_text = "\n".join(parts)
            return {
                "status": outcome.status,
                "exit_code": outcome.exit_code,
                "status_code": 200 if outcome.status.endswith("SUCCEEDED") else 0,
                "blocked": False,
                "body": output_text,
                "result_json": outcome.result_json,
                "error": "" if outcome.status.endswith("SUCCEEDED") else outcome.error_message,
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
    def _record_observation(
        snapshot: CheckpointStateSnapshot,
        tool_name: str,
        arguments: dict[str, Any],
        result: dict[str, Any],
    ) -> None:
        """Append structured HTTP evidence so the next planning step can see clues."""
        raw_url = str(result.get("url") or arguments.get("url") or arguments.get("tool_name") or "")
        method = str(result.get("method") or arguments.get("method") or "").upper()
        status = result.get("status_code", 0)
        blocked = bool(result.get("blocked", False))
        reason = str(result.get("block_reason") or "")
        error = str(result.get("error") or "")
        line = f"- {tool_name} {method} {raw_url} => status={status}".replace("  ", " ")
        if blocked:
            line += f" blocked={reason or 'true'}"
        if error:
            line += f" error={error[:200]}"
        parts = [line]
        body = str(result.get("body") or "")
        headers_raw = result.get("headers")
        headers = headers_raw if isinstance(headers_raw, dict) else None
        if body or headers:
            evidence = extract_http_evidence(body, headers)
            if evidence.clue_lines:
                parts.append("  [高价值线索]")
                parts.extend(f"  - {clue}" for clue in evidence.clue_lines)
            if evidence.body_excerpt:
                parts.append(
                    f"  [响应正文摘要 {min(len(body), len(evidence.body_excerpt))} 字符] "
                    f"{evidence.body_excerpt}"
                )
            existing_clues = snapshot.discovered_clues or []
            seen = {(str(c.get("kind")), str(c.get("value"))) for c in existing_clues}
            for clue in evidence.clues:
                key = (clue.get("kind", ""), clue.get("value", ""))
                if key in seen:
                    continue
                seen.add(key)
                existing_clues.append(clue)
            snapshot.discovered_clues = existing_clues[-80:]
        block = "\n".join(parts)[:5200]
        marker = "\n\nRecent tool observations:\n"
        base = snapshot.working_memory_summary or ""
        if marker in base:
            head, tail = base.split(marker, 1)
            blocks = [part for part in tail.split("\n\n") if part.strip()]
        else:
            head, blocks = base, []
        blocks.append(block)
        blocks = blocks[-2:]
        tail_text = "\n\n".join(blocks)
        head_text = head.rstrip()
        budget = MAX_WORKING_MEMORY_CHARS - len(marker) - len(tail_text)
        if budget < 0:
            tail_text = tail_text[-MAX_WORKING_MEMORY_CHARS:]
            head_text = ""
        elif len(head_text) > budget:
            head_text = head_text[: max(0, budget - 1)].rstrip()
        snapshot.working_memory_summary = f"{head_text}{marker}{tail_text}"

    @staticmethod
    def _summarize_result(result: dict[str, Any]) -> dict[str, Any]:
        body = str(result.get("body") or "")
        return {
            "status_code": result.get("status_code", 0),
            "blocked": bool(result.get("blocked", False)),
            "block_reason": result.get("block_reason", ""),
            "error": result.get("error", ""),
            "duplicate": bool(result.get("duplicate", False)),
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
        return await apply_verification(
            session,
            engagement,
            snapshot,
            tool_checkpoint_id,
            branch_name,
            result,
            arguments,
            verifier,
            asset_id,
            human_note,
            config=self._config,
            gateway=self._gateway,
            embedder=self._embedder,
            events=self._events,
        )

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
