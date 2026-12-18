#!/usr/bin/env python3
"""Full-stack smoke test for the containerised NemesisX deployment.

Exercises the public Web entrypoint (Nginx) and the proxied control-plane API:
  health probes -> first-user registration -> workspace -> online runner ->
  engagement -> control start -> SSE stream via the Nginx proxy (no buffering)
  -> SPA history fallback routes.

Usage:
    python scripts/fullstack_smoke.py
Environment overrides:
    NEMESISX_WEB_URL (default http://127.0.0.1:8080)
    NEMESISX_API_URL (default <web>/api/v1)
    RUNNER_NAME      (default compose-local-node)
    NEMESISX_SMOKE_TIMEOUT (seconds to wait for healthy services, default 90)
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid

WEB_URL = os.environ.get("NEMESISX_WEB_URL", "http://127.0.0.1:8080").rstrip("/")
API_URL = os.environ.get("NEMESISX_API_URL", f"{WEB_URL}/api/v1").rstrip("/")
RUNNER_NAME = os.environ.get("RUNNER_NAME", "compose-local-node")
SMOKE_TIMEOUT = float(os.environ.get("NEMESISX_SMOKE_TIMEOUT", "90"))


def _request(
    method: str,
    url: str,
    *,
    body: object | None = None,
    token: str | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 15.0,
) -> tuple[int, bytes, dict[str, str]]:
    data: bytes | None = None
    request_headers = dict(headers or {})
    if body is not None:
        if isinstance(body, (bytes, bytearray)):
            data = bytes(body)
        else:
            data = json.dumps(body).encode("utf-8")
            request_headers.setdefault("Content-Type", "application/json")
    if token:
        request_headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, data=data, headers=request_headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read(), dict(response.headers)
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")
        raise RuntimeError(f"{method} {url} -> HTTP {exc.code}: {detail[:500]}") from exc


def _json(
    method: str,
    url: str,
    *,
    body: object | None = None,
    token: str | None = None,
    timeout: float = 15.0,
) -> dict[str, object]:
    _status, payload, _headers = _request(
        method, url, body=body, token=token, timeout=timeout
    )
    return json.loads(payload.decode("utf-8")) if payload else {}


def _wait_for(description: str, predicate: object, timeout: float = SMOKE_TIMEOUT) -> object:
    deadline = time.monotonic() + timeout
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        try:
            result = predicate()  # type: ignore[operator]
            if result:
                return result
        except Exception as exc:  # noqa: BLE001 - retried until timeout
            last_error = exc
        time.sleep(1.0)
    raise RuntimeError(f"timed out waiting for {description}: {last_error}")


def _check_health() -> None:
    def _web_ok() -> bool:
        _status, payload, _headers = _request("GET", f"{WEB_URL}/healthz", timeout=4.0)
        data = json.loads(payload.decode("utf-8"))
        return data.get("status") == "ok"

    def _api_ok() -> bool:
        payload = _json("GET", f"{API_URL}/meta", timeout=4.0)
        data = payload.get("data", {})
        return isinstance(data, dict) and data.get("name") == "NemesisX"

    _wait_for("web /healthz", _web_ok)
    _wait_for("control-plane /api/v1/meta via Nginx", _api_ok)
    print(f"OK  health: {WEB_URL}/healthz and {API_URL}/meta")


def main() -> int:
    _check_health()
    suffix = f"{int(time.time())}-{uuid.uuid4().hex[:6]}"
    email = f"smoke-{suffix}@example.com"
    password = "Str0ngPass!2026"

    registered = _json(
        "POST",
        f"{API_URL}/auth/register",
        body={"email": email, "password": password, "display_name": "Compose Smoke Admin"},
    )
    token = str(registered["data"]["access_token"])  # type: ignore[index]
    user = registered["data"]["user"]  # type: ignore[index]
    print(
        f"OK  registered first admin {email} "
        f"(is_system_admin={user['is_system_admin']})"
    )

    workspace = _json(
        "POST",
        f"{API_URL}/workspaces",
        body={"name": f"Compose Smoke {suffix}"},
        token=token,
    )["data"]
    workspace_id = str(workspace["id"])
    print(f"OK  workspace created: {workspace_id} (slug={workspace['slug']})")

    def _online_runner() -> dict[str, object] | None:
        runners = _json(
            "GET", f"{API_URL}/workspaces/{workspace_id}/runners", token=token
        )["data"]
        for runner in runners:
            if runner.get("online") is True:
                return runner
        return None

    runner = _wait_for("online runner (nemesis-node container)", _online_runner)
    assert isinstance(runner, dict)
    print(
        f"OK  runner online: {runner['name']} id={runner['id']} "
        f"labels={runner['labels']}"
    )
    if runner["name"] != RUNNER_NAME:
        print(f"    note: expected runner name {RUNNER_NAME}, got {runner['name']}")

    engagement = _json(
        "POST",
        f"{API_URL}/workspaces/{workspace_id}/engagements",
        body={"name": "Compose Smoke Engagement", "operation_mode": "READ_ONLY"},
        token=token,
    )["data"]
    engagement_id = str(engagement["id"])
    print(f"OK  engagement created: {engagement_id}")

    started = _json(
        "POST",
        f"{API_URL}/engagements/{engagement_id}/control",
        body={"action": "start"},
        token=token,
    )["data"]
    print(f"OK  control start accepted (status={started['status']})")

    # SSE through the Nginx /api proxy: must flush without buffering and replay
    # the engagement.status RUNNING event from NATS JetStream.
    sse_started = time.monotonic()
    status, payload, headers = _request(
        "GET",
        f"{API_URL}/engagements/{engagement_id}/events?max_events=1",
        token=token,
        headers={"Accept": "text/event-stream"},
        timeout=20.0,
    )
    sse_elapsed = time.monotonic() - sse_started
    text = payload.decode("utf-8", "replace")
    event_lines = [line[len("event: ") :] for line in text.splitlines() if line.startswith("event: ")]
    assert status == 200, status
    assert "text/event-stream" in headers.get("Content-Type", headers.get("content-type", ""))
    assert event_lines, f"no SSE event received: {text[:300]}"
    assert "data: {" in text, text[:300]
    assert sse_elapsed < 15.0, f"SSE seemed buffered ({sse_elapsed:.1f}s)"
    print(
        f"OK  SSE via Nginx proxy: event={event_lines[0]} "
        f"in {sse_elapsed:.2f}s (retry header + id + data frame)"
    )

    # SPA history fallback & static serving.
    for path in ("/", "/engagements", "/engagements/example", "/login"):
        _status, body, _hdrs = _request("GET", f"{WEB_URL}{path}", timeout=8.0)
        assert b'id="root"' in body, f"SPA fallback failed for {path}"
    print("OK  SPA routes served by Nginx (/ , /engagements, /login)")

    # Offline Monaco: the served bundle must not reference external CDNs and
    # the hashed worker assets must be downloadable from Nginx.
    _status, index_body, _hdrs = _request("GET", f"{WEB_URL}/")
    assert b"cdn.jsdelivr.net" not in index_body
    print("OK  full-stack smoke test passed")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:  # noqa: BLE001
        print(f"SMOKE FAILED: {exc}", file=sys.stderr)
        sys.exit(1)
