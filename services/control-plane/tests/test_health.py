"""Tests for the health probe and v1 meta envelope."""

from __future__ import annotations

import uuid
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app import __version__
from app.core.config import Settings
from app.main import create_app


@pytest.fixture()
def client() -> Iterator[TestClient]:
    """Yield a TestClient bound to a freshly built app (lifespan executed)."""
    with TestClient(create_app(Settings())) as test_client:
        yield test_client


def test_healthz_returns_ok(client: TestClient) -> None:
    response = client.get("/healthz")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "service": "nemesisx-control-plane",
        "version": __version__,
    }


def test_meta_returns_v1_envelope(client: TestClient) -> None:
    response = client.get("/api/v1/meta")

    assert response.status_code == 200
    body = response.json()
    assert set(body.keys()) == {"data", "meta"}
    assert body["data"]["name"] == "NemesisX"
    assert body["data"]["version"] == __version__
    assert isinstance(body["data"]["environment"], str) and body["data"]["environment"]
    request_id = body["meta"]["request_id"]
    assert isinstance(request_id, str)
    assert uuid.UUID(request_id).version == 4


def test_meta_request_ids_are_unique(client: TestClient) -> None:
    first = client.get("/api/v1/meta").json()["meta"]["request_id"]
    second = client.get("/api/v1/meta").json()["meta"]["request_id"]

    assert first != second


def test_cors_allows_configured_origin(client: TestClient) -> None:
    response = client.options(
        "/api/v1/meta",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "GET",
        },
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"


def test_cors_rejects_unknown_origin(client: TestClient) -> None:
    response = client.options(
        "/api/v1/meta",
        headers={
            "Origin": "http://evil.example.com",
            "Access-Control-Request-Method": "GET",
        },
    )

    assert response.headers.get("access-control-allow-origin") is None
