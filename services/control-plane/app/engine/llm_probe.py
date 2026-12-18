"""Minimal connectivity probe for LLM router endpoints."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote, urlsplit

import httpx

from app.domain.enums import LlmProvider
from app.engine.llm_types import ANTHROPIC_VERSION


@dataclass(slots=True)
class ProbeResult:
    """Outcome of a lightweight endpoint reachability check."""

    ok: bool
    latency_ms: int
    status_code: int | None = None
    message: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "latency_ms": self.latency_ms,
            "status_code": self.status_code,
            "message": self.message,
        }


def _build_probe_request(
    provider: LlmProvider, base_url: str, api_key: str | None
) -> tuple[str, dict[str, str]]:
    base = base_url.strip().rstrip("/")
    parsed = urlsplit(base)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("接口地址需以 http:// 或 https:// 开头")
    path = parsed.path.rstrip("/")
    headers: dict[str, str] = {"Accept": "application/json"}
    if provider is LlmProvider.OPENAI_COMPAT:
        suffix = "" if path.endswith("/models") else ("/models" if path else "/v1/models")
        url = base + suffix
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
    elif provider is LlmProvider.ANTHROPIC:
        suffix = "" if path.endswith("/models") else ("/models" if path else "/v1/models")
        url = base + suffix
        headers["anthropic-version"] = ANTHROPIC_VERSION
        if api_key:
            headers["x-api-key"] = api_key
    elif provider is LlmProvider.GEMINI:
        if path.endswith("/models"):
            suffix = ""
        elif path.endswith("/v1beta") or path.endswith("/v1"):
            suffix = "/models"
        else:
            suffix = "/v1beta/models"
        url = base + suffix
        if api_key:
            separator = "&" if "?" in url else "?"
            url = f"{url}{separator}key={quote(api_key, safe='')}"
    else:
        url = base + ("/api/tags" if not path.endswith("/api/tags") else "")
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
    return url, headers


def _redact(text: str, api_key: str | None) -> str:
    if api_key:
        return text.replace(api_key, "***")
    return text


async def probe_llm_connection(
    *,
    provider: str,
    base_url: str,
    model_name: str = "",
    api_key: str | None = None,
    timeout: float = 5.0,
    client: httpx.AsyncClient | None = None,
) -> ProbeResult:
    """Call the provider's model listing endpoint and report latency/error."""
    del model_name
    try:
        provider_enum = LlmProvider(provider.strip().upper())
    except ValueError:
        return ProbeResult(ok=False, latency_ms=0, message="不支持的模型服务商")
    try:
        url, headers = _build_probe_request(provider_enum, base_url, api_key)
    except ValueError as exc:
        return ProbeResult(ok=False, latency_ms=0, message=str(exc))

    started = time.monotonic()
    owned_client = client is None
    http_client = client or httpx.AsyncClient(timeout=timeout, follow_redirects=False)
    try:
        response = await http_client.get(url, headers=headers, timeout=timeout)
        latency_ms = int((time.monotonic() - started) * 1000)
        if 200 <= response.status_code < 300:
            return ProbeResult(
                ok=True,
                latency_ms=latency_ms,
                status_code=response.status_code,
                message="连接成功",
            )
        snippet = _redact(
            response.text[:160].replace("\n", " ").strip(), api_key
        )
        detail = f"服务返回 HTTP {response.status_code}"
        if snippet:
            detail = f"{detail}：{snippet}"
        return ProbeResult(
            ok=False,
            latency_ms=latency_ms,
            status_code=response.status_code,
            message=detail,
        )
    except httpx.TimeoutException:
        latency_ms = int((time.monotonic() - started) * 1000)
        return ProbeResult(
            ok=False,
            latency_ms=latency_ms,
            message=f"连接超时（{timeout:.0f} 秒）",
        )
    except httpx.HTTPError as exc:
        latency_ms = int((time.monotonic() - started) * 1000)
        message = _redact(str(exc), api_key)[:160]
        return ProbeResult(
            ok=False,
            latency_ms=latency_ms,
            message=f"网络连接失败：{message}",
        )
    finally:
        if owned_client:
            await http_client.aclose()
