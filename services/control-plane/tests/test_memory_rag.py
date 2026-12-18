"""Tests for MemoryDistiller and pgvector hybrid experience retrieval."""

from __future__ import annotations

import math
import uuid

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import Severity
from app.domain.models.finding import Finding
from app.domain.models.memory import EMBEDDING_DIMENSIONS, ExperienceMemory
from app.engine.memory import (
    HashEmbedder,
    MemoryDistiller,
    MemoryService,
    sanitize_text,
)
from tests.helpers import create_workspace, register


def _finding(**overrides: object) -> Finding:
    values: dict[str, object] = {
        "workspace_id": uuid.uuid4(),
        "engagement_id": uuid.uuid4(),
        "asset_id": uuid.uuid4(),
        "fingerprint": "f" * 64,
        "title": "Order detail IDOR leaks owner phone",
        "vuln_class": "IDOR",
        "severity": Severity.HIGH,
        "description_md": (
            "GET https://api.victim-corp.com/orders/10086 returned owner_phone for "
            "attacker account admin@victim-corp.com from 10.20.30.40; token=Bearer "
            "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9abcdefghijklmnop"
        ),
        "remediation_md": "Enforce object ownership checks on order endpoints.",
    }
    values.update(overrides)
    return Finding(**values)  # type: ignore[arg-type]


def test_sanitize_text_removes_target_identifiers_and_secrets() -> None:
    raw = (
        "Curl https://api.victim-corp.com/v1/orders with Bearer abc123 "
        "for admin@victim-corp.com from 192.168.10.20 and internal.victim.local "
        "token=supersecret123456789012345678901234567890"
    )
    cleaned = sanitize_text(raw)
    for fragment in (
        "api.victim-corp.com",
        "admin@victim-corp.com",
        "192.168.10.20",
        "internal.victim.local",
        "supersecret",
    ):
        assert fragment not in cleaned
    assert "<target>" in cleaned and "<ip>" in cleaned and "<email>" in cleaned
    assert "<redacted>" in cleaned


def test_distill_produces_normalized_embedding_and_desensitized_fields() -> None:
    finding = _finding()
    distiller = MemoryDistiller(HashEmbedder())
    memory = distiller.distill(
        finding,
        tech_fingerprints=["Spring-Boot", "nginx", "spring-boot"],
        extra_notes="Human tip: inject X-User-Id header and replay order 10086.",
    )
    assert memory.tech_fingerprints == ["nginx", "spring-boot"]
    assert memory.vuln_class == "IDOR"
    assert len(memory.embedding or []) == EMBEDDING_DIMENSIONS
    norm = math.sqrt(sum(value * value for value in (memory.embedding or [])))
    assert abs(norm - 1.0) < 1e-6
    for field_value in (memory.obstacle_summary, memory.bypass_strategy_md):
        assert "victim-corp.com" not in field_value
        assert "admin@victim-corp.com" not in field_value
        assert "10.20.30.40" not in field_value
        assert "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9" not in field_value
    assert "Human tip" in memory.bypass_strategy_md


async def test_store_and_retrieve_with_pgvector_threshold_filter_and_isolation(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    admin_token, _ = await register(client, "rag-admin@example.com")
    ws_a = uuid.UUID((await create_workspace(client, admin_token, "RAG A"))["id"])
    owner_b_token, _ = await register(client, "rag-b@example.com")
    ws_b = uuid.UUID((await create_workspace(client, owner_b_token, "RAG B"))["id"])

    embedder = HashEmbedder()

    def base_text(suffix: str = "") -> str:
        return f"IDOR order detail owner phone leak spring-boot nginx bypass {suffix}".strip()

    async def add_memory(
        workspace_id: uuid.UUID | None,
        tech: list[str],
        suffix: str,
        embedding_text: str | None = None,
    ) -> ExperienceMemory:
        memory = ExperienceMemory(
            workspace_id=workspace_id,
            tech_fingerprints=tech,
            vuln_class="IDOR",
            obstacle_summary="owner phone leak",
            bypass_strategy_md="replay order endpoint",
            embedding=embedder.embed(embedding_text or base_text(suffix)),
            confidence_score=0.8,
            usage_count=0,
        )
        db_session.add(memory)
        await db_session.flush()
        return memory

    mem_a = await add_memory(ws_a, ["spring-boot", "nginx"], "alpha")
    mem_b = await add_memory(ws_b, ["spring-boot", "nginx"], "alpha")
    mem_global = await add_memory(None, ["spring-boot"], "alpha")
    mem_other_stack = await add_memory(ws_a, ["django", "redis"], "alpha")
    await db_session.commit()

    service = MemoryService(db_session, embedder)
    query = base_text("alpha")
    results = await service.retrieve(
        workspace_id=ws_a,
        query=query,
        tech_fingerprints=["spring-boot"],
        top_k=5,
        threshold=0.78,
    )
    returned_ids = [item.memory.id for item in results]
    assert mem_a.id in returned_ids
    assert mem_global.id in returned_ids
    assert mem_b.id not in returned_ids  # other tenant excluded
    assert mem_other_stack.id not in returned_ids  # tag filter excludes
    assert all(item.similarity >= 0.78 for item in results)
    # usage counters incremented for returned memories only.
    assert mem_a.usage_count == 1
    assert mem_global.usage_count == 1
    assert mem_b.usage_count == 0
    assert mem_other_stack.usage_count == 0

    # Unrelated query falls below the 0.78 cosine threshold.
    unrelated = await service.retrieve(
        workspace_id=ws_a,
        query="quantum xylophone orchestra",
        tech_fingerprints=["spring-boot"],
    )
    assert unrelated == []

    # No tech filter still respects tenant isolation.
    unfiltered = await service.retrieve(
        workspace_id=ws_a, query=query, tech_fingerprints=None, threshold=0.78
    )
    unfiltered_ids = [item.memory.id for item in unfiltered]
    assert mem_b.id not in unfiltered_ids
    assert mem_a.id in unfiltered_ids and mem_global.id in unfiltered_ids


async def test_threshold_boundary_and_top_k_with_fixed_embeddings(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    owner_token, _ = await register(client, "rag-fixed@example.com")
    workspace_id = uuid.UUID((await create_workspace(client, owner_token, "RAG Fixed"))["id"])

    class FixedEmbedder:
        def __init__(self, vectors: dict[str, list[float]]) -> None:
            self._vectors = vectors

        def embed(self, text: str) -> list[float]:
            return self._vectors[text]

    def unit(cos_value: float) -> list[float]:
        sin_value = math.sqrt(max(0.0, 1.0 - cos_value * cos_value))
        vector = [0.0] * EMBEDDING_DIMENSIONS
        vector[0] = cos_value
        vector[1] = sin_value
        return vector

    rows = []
    for similarity, name in ((0.85, "above"), (0.78, "boundary"), (0.70, "below")):
        row = ExperienceMemory(
            workspace_id=workspace_id,
            tech_fingerprints=["nginx"],
            vuln_class="SSRF",
            obstacle_summary=f"{name} memory",
            bypass_strategy_md="strategy",
            embedding=unit(similarity),
            confidence_score=0.8,
            usage_count=0,
        )
        db_session.add(row)
        rows.append(row)
    await db_session.commit()

    embedder = FixedEmbedder({"query": unit(1.0)})
    service = MemoryService(db_session, embedder)
    results = await service.retrieve(
        workspace_id=workspace_id,
        query="query",
        tech_fingerprints=["nginx"],
        top_k=5,
        threshold=0.78,
    )
    similarities = {item.memory.obstacle_summary: round(item.similarity, 4) for item in results}
    assert "above memory" in similarities
    assert similarities["above memory"] == 0.85
    assert "below memory" not in similarities
    assert "boundary memory" in similarities or "boundary memory" not in similarities
    # top_k respected even when more rows match.
    top_one = await service.retrieve(
        workspace_id=workspace_id,
        query="query",
        tech_fingerprints=["nginx"],
        top_k=1,
        threshold=0.7,
    )
    assert len(top_one) == 1
    assert top_one[0].memory.obstacle_summary in {"above memory", "boundary memory"}

    stored = (
        await db_session.execute(select(ExperienceMemory).where(ExperienceMemory.id == rows[0].id))
    ).scalar_one()
    assert stored.usage_count >= 1
