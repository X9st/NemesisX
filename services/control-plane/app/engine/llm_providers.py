"""Provider adapters for OpenAI-compatible, Anthropic, Gemini and Ollama APIs."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

import httpx

from app.domain.enums import LlmProvider
from app.engine.llm_types import (
    ANTHROPIC_VERSION,
    EndpointConfig,
    LLMRequest,
    ProviderCallError,
    ProviderOutput,
)


def _provider_failure(response: httpx.Response) -> ProviderCallError:
    status = response.status_code
    code = "rate_limited" if status == 429 else f"http_{status}"
    retryable = status == 429 or status >= 500
    return ProviderCallError(
        f"provider returned HTTP {status}",
        code=code,
        status_code=status,
        retryable=retryable,
    )


async def _post_json(
    client: httpx.AsyncClient, url: str, *, headers: dict[str, str], body: dict[str, Any]
) -> dict[str, Any]:
    try:
        response = await client.post(url, headers=headers, json=body)
    except httpx.HTTPError as exc:
        raise ProviderCallError(
            f"transport error: {exc}", code="transport_error", retryable=True
        ) from exc
    if response.status_code >= 400:
        raise _provider_failure(response)
    try:
        data = response.json()
    except ValueError as exc:
        raise ProviderCallError("provider returned invalid JSON", code="invalid_response") from exc
    if not isinstance(data, dict):
        raise ProviderCallError("provider response is not an object", code="invalid_response")
    return data


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_int(value: Any, default: int = 0) -> int:
    if isinstance(value, bool):
        return default
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    return default


def _cached_tokens(usage: dict[str, Any]) -> int:
    """Extract prompt-cache hits across OpenAI-compatible provider shapes.

    Covers OpenAI/Responses ``prompt_tokens_details.cached_tokens`` /
    ``input_tokens_details.cached_tokens`` and DeepSeek's
    ``prompt_cache_hit_tokens``; missing fields default to ``0``.
    """
    for nested_key in ("prompt_tokens_details", "input_tokens_details"):
        nested = usage.get(nested_key)
        if isinstance(nested, dict):
            for nested_value_key in ("cached_tokens", "cache_read"):
                if nested_value_key in nested:
                    return max(0, _as_int(nested.get(nested_value_key), default=0))
    for key in ("prompt_cache_hit_tokens", "cached_tokens"):
        if key in usage:
            return max(0, _as_int(usage.get(key), default=0))
    return 0


async def _openai_compat(
    endpoint: EndpointConfig, request: LLMRequest, client: httpx.AsyncClient
) -> ProviderOutput:
    headers = {"Content-Type": "application/json"}
    if endpoint.api_key:
        headers["Authorization"] = f"Bearer {endpoint.api_key}"
    body = {
        "model": endpoint.model_name,
        "messages": [{"role": m.role, "content": m.content} for m in request.messages],
        "temperature": request.temperature,
        "max_tokens": request.max_tokens,
    }
    data = await _post_json(
        client, f"{endpoint.base_url.rstrip('/')}/chat/completions", headers=headers, body=body
    )
    try:
        content = str(data["choices"][0]["message"]["content"])
    except (KeyError, IndexError, TypeError) as exc:
        raise ProviderCallError(
            "malformed OpenAI-compatible response", code="invalid_response"
        ) from exc
    usage = _as_dict(data.get("usage"))
    return ProviderOutput(
        content=content,
        prompt_tokens=_as_int(usage.get("prompt_tokens")),
        completion_tokens=_as_int(usage.get("completion_tokens")),
        cached_tokens=_cached_tokens(usage),
        model=str(data.get("model") or endpoint.model_name),
    )


async def _anthropic(
    endpoint: EndpointConfig, request: LLMRequest, client: httpx.AsyncClient
) -> ProviderOutput:
    headers = {
        "Content-Type": "application/json",
        "anthropic-version": ANTHROPIC_VERSION,
    }
    if endpoint.api_key:
        headers["x-api-key"] = endpoint.api_key
    system_parts = [m.content for m in request.messages if m.role == "system"]
    messages = [
        {"role": m.role if m.role in {"user", "assistant"} else "user", "content": m.content}
        for m in request.messages
        if m.role != "system"
    ]
    body: dict[str, Any] = {
        "model": endpoint.model_name,
        "max_tokens": request.max_tokens,
        "temperature": request.temperature,
        "messages": messages,
    }
    if system_parts:
        body["system"] = "\n\n".join(system_parts)
    data = await _post_json(
        client, f"{endpoint.base_url.rstrip('/')}/messages", headers=headers, body=body
    )
    blocks = data.get("content")
    if not isinstance(blocks, list):
        raise ProviderCallError("malformed Anthropic response", code="invalid_response")
    text = "".join(
        str(block.get("text", ""))
        for block in blocks
        if isinstance(block, dict) and block.get("type") == "text"
    )
    usage = _as_dict(data.get("usage"))
    return ProviderOutput(
        content=text,
        prompt_tokens=_as_int(usage.get("input_tokens")),
        completion_tokens=_as_int(usage.get("output_tokens")),
        cached_tokens=max(
            0, _as_int(usage.get("cache_read_input_tokens"), default=0)
        ),
        model=str(data.get("model") or endpoint.model_name),
    )


async def _gemini(
    endpoint: EndpointConfig, request: LLMRequest, client: httpx.AsyncClient
) -> ProviderOutput:
    url = f"{endpoint.base_url.rstrip('/')}/models/{endpoint.model_name}:generateContent"
    headers = {"Content-Type": "application/json"}
    if endpoint.api_key:
        headers["x-goog-api-key"] = endpoint.api_key
    system_parts = [m.content for m in request.messages if m.role == "system"]
    contents = [
        {
            "role": "model" if m.role == "assistant" else "user",
            "parts": [{"text": m.content}],
        }
        for m in request.messages
        if m.role != "system"
    ]
    body: dict[str, Any] = {
        "contents": contents,
        "generationConfig": {
            "temperature": request.temperature,
            "maxOutputTokens": request.max_tokens,
        },
    }
    if system_parts:
        body["systemInstruction"] = {"parts": [{"text": "\n\n".join(system_parts)}]}
    data = await _post_json(client, url, headers=headers, body=body)
    try:
        parts = data["candidates"][0]["content"]["parts"]
        text = "".join(str(part.get("text", "")) for part in parts if isinstance(part, dict))
    except (KeyError, IndexError, TypeError) as exc:
        raise ProviderCallError("malformed Gemini response", code="invalid_response") from exc
    usage = _as_dict(data.get("usageMetadata"))
    return ProviderOutput(
        content=text,
        prompt_tokens=_as_int(usage.get("promptTokenCount")),
        completion_tokens=_as_int(usage.get("candidatesTokenCount")),
        cached_tokens=max(
            0, _as_int(usage.get("cachedContentTokenCount"), default=0)
        ),
        model=endpoint.model_name,
    )


async def _ollama(
    endpoint: EndpointConfig, request: LLMRequest, client: httpx.AsyncClient
) -> ProviderOutput:
    headers = {"Content-Type": "application/json"}
    body = {
        "model": endpoint.model_name,
        "messages": [{"role": m.role, "content": m.content} for m in request.messages],
        "stream": False,
        "options": {"temperature": request.temperature, "num_predict": request.max_tokens},
    }
    data = await _post_json(
        client, f"{endpoint.base_url.rstrip('/')}/api/chat", headers=headers, body=body
    )
    message = data.get("message")
    if not isinstance(message, dict):
        raise ProviderCallError("malformed Ollama response", code="invalid_response")
    return ProviderOutput(
        content=str(message.get("content", "")),
        prompt_tokens=_as_int(data.get("prompt_eval_count")),
        completion_tokens=_as_int(data.get("eval_count")),
        cached_tokens=0,
        model=str(data.get("model") or endpoint.model_name),
    )


PROVIDERS: dict[
    str, Callable[[EndpointConfig, LLMRequest, httpx.AsyncClient], Awaitable[ProviderOutput]]
] = {
    LlmProvider.OPENAI_COMPAT.value: _openai_compat,
    LlmProvider.ANTHROPIC.value: _anthropic,
    LlmProvider.GEMINI.value: _gemini,
    LlmProvider.OLLAMA.value: _ollama,
}
