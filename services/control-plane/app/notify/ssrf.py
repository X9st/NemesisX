"""SSRF protection: URL validation, DNS resolution checks and pinned HTTP.

Outbound notification requests resolve the target host exactly once, reject
any address in a forbidden range (loopback, private, link-local / cloud
metadata, multicast, reserved, unspecified, and IPv4-mapped IPv6 variants of
those), then connect to the pinned IP while keeping the original ``Host``
header and TLS SNI hostname.  This defeats DNS rebinding because the socket
never consults the resolver a second time.
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import httpx

Resolver = Callable[[str, int], Awaitable[list[str]]]

_DEFAULT_PORTS: dict[str, int] = {"http": 80, "https": 443}
_FORBIDDEN_HOSTS: frozenset[str] = frozenset(
    {"localhost", "metadata", "metadata.google.internal"}
)
_FORBIDDEN_SUFFIXES: tuple[str, ...] = (".localhost", ".local", ".internal")


class SSRFError(ValueError):
    """Raised when a target URL or host resolves to a forbidden destination."""


def is_forbidden_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """Return True for addresses an outbound request must never reach."""
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        return is_forbidden_ip(ip.ipv4_mapped)
    return bool(
        ip.is_loopback
        or ip.is_private
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def _parse_ip(value: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    candidate = value.strip().strip("[]")
    if "%" in candidate:
        candidate = candidate.split("%", 1)[0]
    try:
        return ipaddress.ip_address(candidate)
    except ValueError:
        return None


def _normalize_hostname(host: str) -> str:
    return host.strip().lower().rstrip(".")


def _is_forbidden_hostname(host: str) -> bool:
    return host in _FORBIDDEN_HOSTS or host.endswith(_FORBIDDEN_SUFFIXES)


async def _default_resolver(host: str, port: int) -> list[str]:
    loop = asyncio.get_running_loop()
    infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    addresses: list[str] = []
    for info in infos:
        sockaddr = info[4]
        address = str(sockaddr[0])
        if address not in addresses:
            addresses.append(address)
    return addresses


async def resolve_host_ips(
    host: str, port: int, resolver: Resolver | None = None
) -> tuple[str, ...]:
    """Resolve ``host`` to canonical IP strings, rejecting forbidden names.

    IP literals are returned without consulting the resolver.  Empty or
    unparsable resolver answers raise :class:`SSRFError`.
    """
    normalized = _normalize_hostname(host)
    if not normalized:
        raise SSRFError("host is empty")
    literal = _parse_ip(normalized)
    if literal is not None:
        return (str(literal),)
    if _is_forbidden_hostname(normalized):
        raise SSRFError("host is a forbidden internal name")
    raw: list[str]
    if resolver is not None:
        raw = [str(item) for item in await resolver(normalized, port)]
    else:
        raw = await _default_resolver(normalized, port)
    resolved: list[str] = []
    for item in raw:
        ip = _parse_ip(item)
        if ip is None:
            raise SSRFError("host resolved to an unparsable address")
        text = str(ip)
        if text not in resolved:
            resolved.append(text)
    if not resolved:
        raise SSRFError("host did not resolve to any address")
    return tuple(resolved)


@dataclass(frozen=True, slots=True)
class ResolvedTarget:
    """Validated URL plus the pinned address the socket must connect to."""

    url: str
    scheme: str
    host: str
    port: int
    path_and_query: str
    resolved_ips: tuple[str, ...]
    connect_ip: str


async def resolve_and_validate_url(
    url: str,
    *,
    resolver: Resolver | None = None,
    allow_private: bool = False,
) -> ResolvedTarget:
    """Validate ``url`` and resolve it to a non-forbidden pinned address."""
    if not isinstance(url, str) or not url.strip():
        raise SSRFError("URL is empty")
    try:
        parts = urlsplit(url.strip())
    except ValueError as exc:
        raise SSRFError("URL is not parseable") from exc
    scheme = parts.scheme.lower()
    if scheme not in _DEFAULT_PORTS:
        raise SSRFError("URL scheme must be http or https")
    if "@" in parts.netloc or parts.username is not None or parts.password is not None:
        raise SSRFError("URL credentials are not allowed")
    raw_host = parts.hostname
    if raw_host is None:
        raise SSRFError("URL host is missing")
    host = _normalize_hostname(raw_host)
    if not host or any(ch.isspace() for ch in host) or "\\" in host:
        raise SSRFError("URL host is invalid")
    try:
        explicit_port = parts.port
    except ValueError as exc:
        raise SSRFError("URL port is invalid") from exc
    port = explicit_port if explicit_port is not None else _DEFAULT_PORTS[scheme]
    if not 1 <= port <= 65535:
        raise SSRFError("URL port is out of range")

    resolved_ips = await resolve_host_ips(host, port, resolver)
    if not allow_private:
        for ip_text in resolved_ips:
            parsed = _parse_ip(ip_text)
            if parsed is None or is_forbidden_ip(parsed):
                raise SSRFError("URL target resolves to a forbidden address")

    path = parts.path or "/"
    path_and_query = f"{path}?{parts.query}" if parts.query else path
    return ResolvedTarget(
        url=url,
        scheme=scheme,
        host=host,
        port=port,
        path_and_query=path_and_query,
        resolved_ips=resolved_ips,
        connect_ip=resolved_ips[0],
    )


async def safe_request(
    method: str,
    url: str,
    *,
    json_body: Any | None = None,
    headers: Mapping[str, str] | None = None,
    timeout: float = 10.0,
    resolver: Resolver | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> httpx.Response:
    """Perform one HTTP request against a validated, IP-pinned target.

    Redirects are never followed (3xx responses are returned to the caller).
    """
    target = await resolve_and_validate_url(url, resolver=resolver)
    connect_host = (
        f"[{target.connect_ip}]" if ":" in target.connect_ip else target.connect_ip
    )
    pinned_url = (
        f"{target.scheme}://{connect_host}:{target.port}{target.path_and_query}"
    )
    request_headers: dict[str, str] = {
        str(key): str(value)
        for key, value in (headers or {}).items()
        if str(key).lower() != "host"
    }
    host_header = f"[{target.host}]" if ":" in target.host else target.host
    default_port = _DEFAULT_PORTS[target.scheme]
    if target.port != default_port:
        host_header = f"{host_header}:{target.port}"
    request_headers["Host"] = host_header
    extensions: dict[str, Any] = {}
    if target.scheme == "https":
        extensions["sni_hostname"] = target.host

    async with httpx.AsyncClient(
        timeout=timeout, follow_redirects=False, transport=transport
    ) as client:
        return await client.request(
            method,
            pinned_url,
            json=json_body,
            headers=request_headers,
            extensions=extensions or None,
        )
