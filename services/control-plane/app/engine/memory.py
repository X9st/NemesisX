"""Experiential RAG: MemoryDistiller (desensitize + embed) and hybrid retrieval."""

from __future__ import annotations

import hashlib
import math
import re
from dataclasses import dataclass
from typing import Any, Protocol

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.models.finding import Finding
from app.domain.models.memory import EMBEDDING_DIMENSIONS, ExperienceMemory

DEFAULT_SIMILARITY_THRESHOLD = 0.78
DEFAULT_TOP_K = 5

_URL_RE = re.compile(r"https?://[^\s\"'<>]+", re.IGNORECASE)
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_IPV4_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
_DOMAIN_RE = re.compile(
    r"\b(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+"
    r"(?:com|net|org|io|cn|co|internal|local|test|example|dev)\b",
    re.IGNORECASE,
)
_SECRET_RE = re.compile(
    r"(?i)\b(bearer|token|api[_-]?key|password|passwd|secret|cookie)\b\s*[:=]\s*[^\s,;\"']+"
)
_LONG_TOKEN_RE = re.compile(r"\b[A-Za-z0-9_\-]{32,}\b")


def sanitize_text(text: str) -> str:
    """Strip target identifiers and credentials from experience text."""
    value = _URL_RE.sub("<target>", text or "")
    value = _EMAIL_RE.sub("<email>", value)
    value = _SECRET_RE.sub(lambda m: f"{m.group(1)}=<redacted>", value)
    value = _IPV4_RE.sub("<ip>", value)
    value = _DOMAIN_RE.sub("<target>", value)
    value = _LONG_TOKEN_RE.sub("<redacted>", value)
    return value


class Embedder(Protocol):
    """Text -> fixed-size dense vector."""

    def embed(self, text: str) -> list[float]: ...


class HashEmbedder:
    """Deterministic hashed bag-of-words embedder (no external API required).

    Used as the offline/test embedder; production deployments can swap in a
    provider embedding model without changing MemoryService.
    """

    def __init__(self, dimensions: int = EMBEDDING_DIMENSIONS) -> None:
        self.dimensions = dimensions

    def embed(self, text: str) -> list[float]:
        vector = [0.0] * self.dimensions
        tokens = re.findall(r"[a-z0-9]{2,}", (text or "").lower())
        for token in tokens:
            digest = hashlib.sha256(token.encode("utf-8")).digest()
            index = int.from_bytes(digest[:4], "big") % self.dimensions
            sign = 1.0 if digest[4] & 1 else -1.0
            vector[index] += sign
        norm = math.sqrt(sum(component * component for component in vector))
        if norm == 0.0:
            vector[0] = 1.0
            return vector
        return [component / norm for component in vector]


@dataclass(slots=True)
class RetrievedMemory:
    memory: ExperienceMemory
    similarity: float


class MemoryDistiller:
    """Builds desensitized ExperienceMemory rows from findings / interventions."""

    def __init__(self, embedder: Embedder | None = None) -> None:
        self._embedder: Embedder = embedder or HashEmbedder()

    def distill(
        self,
        finding: Finding,
        *,
        workspace_id: Any = None,
        tech_fingerprints: list[str] | None = None,
        extra_notes: str | None = None,
    ) -> ExperienceMemory:
        tech = sorted(
            {str(item).strip().lower() for item in (tech_fingerprints or []) if str(item).strip()}
        )
        if not tech:
            tech = ["generic-web"]
        vuln_class = finding.vuln_class or "UNKNOWN"
        obstacle = (
            sanitize_text(
                finding.description_md or finding.title or "manual verification required"
            ).strip()
            or "manual verification required"
        )
        strategy_sources = [finding.remediation_md or "", extra_notes or ""]
        strategy = sanitize_text(" ".join(part for part in strategy_sources if part)).strip()
        if not strategy:
            strategy = "Replay the verified evidence capsule and apply the recommended fix."
        fingerprint_text = f"{vuln_class} {' '.join(tech)} {obstacle} {strategy}"
        embedding = self._embedder.embed(fingerprint_text)
        return ExperienceMemory(
            workspace_id=workspace_id or finding.workspace_id,
            tech_fingerprints=tech,
            vuln_class=vuln_class,
            obstacle_summary=obstacle[:1000],
            bypass_strategy_md=strategy[:4000],
            embedding=embedding,
            confidence_score=0.75,
            usage_count=0,
        )


class MemoryService:
    """Persists distilled memories and runs hybrid pgvector retrieval."""

    def __init__(
        self,
        session: AsyncSession,
        embedder: Embedder | None = None,
    ) -> None:
        self._session = session
        self._embedder: Embedder = embedder or HashEmbedder()
        self._distiller = MemoryDistiller(self._embedder)

    async def store_finding_memory(
        self,
        *,
        finding: Finding,
        workspace_id: Any = None,
        tech_fingerprints: list[str] | None = None,
        extra_notes: str | None = None,
    ) -> ExperienceMemory:
        memory = self._distiller.distill(
            finding,
            workspace_id=workspace_id,
            tech_fingerprints=tech_fingerprints,
            extra_notes=extra_notes,
        )
        self._session.add(memory)
        await self._session.flush()
        return memory

    async def retrieve(
        self,
        *,
        workspace_id: Any,
        query: str,
        tech_fingerprints: list[str] | None = None,
        top_k: int = DEFAULT_TOP_K,
        threshold: float = DEFAULT_SIMILARITY_THRESHOLD,
    ) -> list[RetrievedMemory]:
        if not query.strip() or top_k <= 0:
            return []
        query_vector = self._embedder.embed(query)
        distance = ExperienceMemory.embedding.cosine_distance(query_vector)
        stmt = select(ExperienceMemory, distance.label("distance")).where(
            ExperienceMemory.embedding.is_not(None),
            or_(
                ExperienceMemory.workspace_id == workspace_id,
                ExperienceMemory.workspace_id.is_(None),
            ),
            distance <= (1.0 - threshold),
        )
        if tech_fingerprints:
            tags = [tag for tag in tech_fingerprints if tag]
            if tags:
                stmt = stmt.where(ExperienceMemory.tech_fingerprints.overlap(tags))
        stmt = stmt.order_by(distance.asc()).limit(top_k)
        rows = (await self._session.execute(stmt)).all()
        results: list[RetrievedMemory] = []
        for memory, raw_distance in rows:
            similarity = 1.0 - float(raw_distance)
            if similarity + 1e-9 < threshold:
                continue
            memory.usage_count = int(memory.usage_count or 0) + 1
            results.append(RetrievedMemory(memory=memory, similarity=round(similarity, 6)))
        await self._session.flush()
        return results


def format_experiences(memories: list[RetrievedMemory]) -> str:
    """Render retrieved experiences as read-only reference cards for prompts."""
    if not memories:
        return "none"
    lines: list[str] = []
    for item in memories:
        memory = item.memory
        lines.append(
            f"- [{memory.vuln_class}] similarity={item.similarity:.2f} "
            f"tech={','.join(memory.tech_fingerprints)} | "
            f"obstacle: {memory.obstacle_summary} | "
            f"strategy: {memory.bypass_strategy_md}"
        )
    return "\n".join(lines)
