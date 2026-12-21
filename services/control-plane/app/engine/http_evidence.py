"""HTTP response clue extraction and semantic request normalization."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

BODY_EXCERPT_CHARS = 3000

_NOISY_QUERY_KEYS = frozenset(
    {
        "_",
        "_r",
        "_t",
        "t",
        "ts",
        "timestamp",
        "r",
        "random",
        "cache",
        "cachebust",
        "cache_buster",
        "v",
    }
)
_STATIC_EXTS = (
    ".css",
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".svg",
    ".ico",
    ".woff",
    ".woff2",
    ".ttf",
    ".eot",
    ".map",
    ".webp",
    ".mp4",
    ".js",
)
_IGNORED_REQUEST_HEADERS = frozenset(
    {"user-agent", "accept-encoding", "connection", "content-length", "host"}
)
_HEADER_CLUE_KEYS = (
    "server",
    "location",
    "content-type",
    "x-powered-by",
    "www-authenticate",
    "set-cookie",
    "access-control-allow-origin",
)
_HEADER_DISPLAY = {
    "server": "Server",
    "location": "Location",
    "content-type": "Content-Type",
    "x-powered-by": "X-Powered-By",
    "www-authenticate": "WWW-Authenticate",
    "set-cookie": "Set-Cookie",
    "access-control-allow-origin": "Access-Control-Allow-Origin",
}

_SCRIPT_SRC_RE = re.compile(r"<script[^>]*\bsrc\s*=\s*[\"']?([^\"'\s>]+)", re.IGNORECASE)
_LINK_HREF_RE = re.compile(r"<link[^>]*\bhref\s*=\s*[\"']?([^\"'\s>]+)", re.IGNORECASE)
_ANCHOR_HREF_RE = re.compile(r"<a[^>]*\bhref\s*=\s*[\"']?([^\"'\s>]+)", re.IGNORECASE)
_FORM_TAG_RE = re.compile(r"<form\b[^>]*>", re.IGNORECASE)
_ACTION_ATTR_RE = re.compile(r"\baction\s*=\s*[\"']?([^\"'\s>]+)", re.IGNORECASE)
_METHOD_ATTR_RE = re.compile(r"\bmethod\s*=\s*[\"']?([^\"'\s>]+)", re.IGNORECASE)
_API_BASE_RE = re.compile(
    r"[\"']?(?:apiURL|apiUrl|api_url|baseURL|baseUrl|base_url|API_BASE|SITE_CONFIG)[\"']?"
    r"\s*[:=]\s*[\"']([^\"']+)[\"']",
    re.IGNORECASE,
)
_CONFIG_SNIPPET_RE = re.compile(
    r"(?:apiURL|apiUrl|baseURL|baseUrl|socketURL|socketUrl|SITE_CONFIG|window\.[A-Za-z_$][\w$]*"
    r"|__INITIAL_STATE__|__NUXT__)[^\n<]{0,300}",
)
_SOCKET_URL_RE = re.compile(
    r"[\"']?(?:socketURL|socketUrl|wsURL|wsUrl|websocketUrl)[\"']?"
    r"\s*[:=]\s*[\"']([^\"']+)[\"']",
    re.IGNORECASE,
)
_WS_URL_RE = re.compile(r"\bwss?://[^\s\"'<>]+", re.IGNORECASE)
_QUOTED_PATH_RE = re.compile(r"[\"'`](/[A-Za-z0-9_\-./{}:]+(?:\?[^\"'`\s]*)?)[\"'`]")
_INTERESTING_PATH_RE = re.compile(
    r"(api|admin|login|logout|auth|oauth|sso|user|order|role|upload|export|import|token|"
    r"graphql|swagger|openapi|manage|dashboard|zcy|system|config)",
    re.IGNORECASE,
)
_STYLE_BLOCK_RE = re.compile(r"<style\b[^>]*>.*?</style>", re.IGNORECASE | re.DOTALL)


@dataclass(slots=True)
class HttpEvidence:
    clue_lines: list[str] = field(default_factory=list)
    clues: list[dict[str, str]] = field(default_factory=list)
    body_excerpt: str = ""


def _unique(items: list[str], limit: int) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for raw in items:
        item = raw.strip()
        if not item or item in seen:
            continue
        seen.add(item)
        result.append(item)
        if len(result) >= limit:
            break
    return result


def _is_static_asset(path: str) -> bool:
    lowered = path.split("?", 1)[0].lower()
    return any(lowered.endswith(ext) for ext in _STATIC_EXTS)


def _header_lookup(headers: Mapping[str, Any] | None) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    if not headers:
        return found
    for key, value in headers.items():
        name = str(key).strip().lower()
        if name not in _HEADER_CLUE_KEYS:
            continue
        values = value if isinstance(value, (list, tuple)) else [value]
        for item in values:
            text = str(item).strip()
            if text:
                found.setdefault(name, []).append(text)
    return found


def _clip(text: str, limit: int) -> str:
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    return text[: limit - 1] + "…"


def extract_http_evidence(
    body: str,
    headers: Mapping[str, Any] | None = None,
    *,
    max_clue_lines: int = 18,
) -> HttpEvidence:
    """Extract structured security clues plus a readable body excerpt."""
    evidence = HttpEvidence()
    text = body or ""
    lower = text[:4000].lower()
    looks_html = any(
        token in lower for token in ("<html", "<script", "<body", "<form", "<!doctype")
    )

    scripts = _unique(_SCRIPT_SRC_RE.findall(text), 20) if looks_html or "<script" in lower else []
    link_hrefs = _unique(_LINK_HREF_RE.findall(text), 12) if looks_html else []
    anchors = (
        [
            href
            for href in _unique(_ANCHOR_HREF_RE.findall(text), 40)
            if not href.startswith(("#", "javascript:", "mailto:", "tel:"))
            and not _is_static_asset(href)
        ][:15]
        if looks_html
        else []
    )
    forms: list[str] = []
    if looks_html:
        for tag in _FORM_TAG_RE.findall(text)[:8]:
            action_match = _ACTION_ATTR_RE.search(tag)
            method_match = _METHOD_ATTR_RE.search(tag)
            action = action_match.group(1) if action_match else ""
            method = (method_match.group(1) if method_match else "GET").upper()
            if action or method != "GET":
                forms.append(f"{method} {action}".strip())
    forms = _unique(forms, 8)

    config_values = _unique(_API_BASE_RE.findall(text), 6)
    config_snippets = _unique(
        [_clip(match.group(0), 260) for match in _CONFIG_SNIPPET_RE.finditer(text)], 4
    )
    socket_urls = _unique(
        _SOCKET_URL_RE.findall(text) + _WS_URL_RE.findall(text),
        6,
    )
    quoted_paths = _unique(
        [
            path
            for path in _QUOTED_PATH_RE.findall(text)
            if not _is_static_asset(path) and _INTERESTING_PATH_RE.search(path)
        ],
        25,
    )

    header_values = _header_lookup(headers)
    header_lines: list[str] = []
    for name in _HEADER_CLUE_KEYS:
        display = _HEADER_DISPLAY.get(name, name)
        for value in header_values.get(name, [])[:4 if name == "set-cookie" else 2]:
            header_lines.append(f"{display}: {_clip(value, 180)}")

    # Clue lines for the planner (ordered by security value).
    if header_lines:
        evidence.clue_lines.append("响应头: " + " | ".join(header_lines[:6]))
    if scripts:
        evidence.clue_lines.append("script src: " + ", ".join(scripts[:12]))
    if config_snippets:
        evidence.clue_lines.append("内联配置: " + " ; ".join(config_snippets[:4]))
    if socket_urls:
        evidence.clue_lines.append("WebSocket: " + ", ".join(socket_urls[:4]))
    if forms:
        evidence.clue_lines.append("表单: " + ", ".join(forms[:6]))
    if link_hrefs:
        evidence.clue_lines.append("link href: " + ", ".join(link_hrefs[:8]))
    if anchors:
        evidence.clue_lines.append("页面链接: " + ", ".join(anchors[:12]))
    if quoted_paths:
        evidence.clue_lines.append("脚本/接口路径: " + ", ".join(quoted_paths[:16]))

    for script in scripts:
        evidence.clues.append({"kind": "js", "value": script})
    for value in config_values:
        evidence.clues.append({"kind": "api_base", "value": value})
    for value in socket_urls:
        evidence.clues.append({"kind": "socket", "value": value})
    for form in forms:
        evidence.clues.append({"kind": "form", "value": form})
    for path in quoted_paths:
        evidence.clues.append({"kind": "api_path", "value": path})
    for href in anchors:
        if _INTERESTING_PATH_RE.search(href):
            evidence.clues.append({"kind": "path", "value": href})

    cleaned = _STYLE_BLOCK_RE.sub(" ", text)
    cleaned = re.sub(r"[ \t\r\f\v]+", " ", cleaned)
    cleaned = re.sub(r"\n\s*\n+", "\n", cleaned).strip()
    if not cleaned:
        cleaned = text.strip()
    evidence.body_excerpt = cleaned[:BODY_EXCERPT_CHARS]

    evidence.clue_lines = evidence.clue_lines[:max_clue_lines]
    return evidence


def normalize_url(raw_url: str) -> str:
    """Normalize homepage-equivalent variants and ignore cache-busting params."""
    url = (raw_url or "").strip()
    if not url:
        return ""
    parts = urlsplit(url)
    scheme = (parts.scheme or "http").lower()
    host = (parts.hostname or "").lower()
    if not host:
        return url
    port = parts.port
    netloc = host
    if port and not ((scheme == "http" and port == 80) or (scheme == "https" and port == 443)):
        netloc = f"{host}:{port}"
    path = parts.path or "/"
    path = re.sub(r"/{2,}", "/", path)
    lowered_path = path.lower()
    if lowered_path in ("/index.html", "/index.htm", "/index.php"):
        path = "/"
    elif lowered_path.endswith("/index.html") or lowered_path.endswith("/index.htm"):
        path = path.rsplit("/", 1)[0] + "/"
    if path != "/" and path.endswith("/"):
        path = path.rstrip("/") or "/"
    pairs = parse_qsl(parts.query, keep_blank_values=True)
    kept = [(key, value) for key, value in pairs if key.lower() not in _NOISY_QUERY_KEYS]
    if path == "/" and not kept:
        query = ""
    else:
        query = urlencode(sorted(kept))
    return urlunsplit((scheme, netloc, path, query, ""))


def normalize_request_key(
    method: str,
    url: str,
    *,
    headers: Mapping[str, Any] | None = None,
    body: str | None = None,
) -> str:
    """Semantic identity for replay_http duplicate detection."""
    method_upper = (method or "GET").strip().upper()
    normalized_url = normalize_url(url)
    header_parts: list[str] = []
    if headers:
        for key, value in headers.items():
            name = str(key).strip().lower()
            if not name or name in _IGNORED_REQUEST_HEADERS:
                continue
            header_parts.append(f"{name}:{str(value).strip()}")
    header_part = "&".join(sorted(header_parts))
    body_part = (body or "").strip()[:600]
    return f"{method_upper} {normalized_url} headers[{header_part}] body[{body_part}]"
