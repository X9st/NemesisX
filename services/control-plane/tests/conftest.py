"""Pytest fixtures: real PostgreSQL test database, migrations, app client.

Integration tests run against a dedicated database (``nemesisx_test``) inside
the PostgreSQL 16 + pgvector container started by ``deploy/docker-compose.yml``.
The database is recreated and migrated with ``alembic upgrade head`` once per
session, and every table is truncated before each test that touches the DB.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import tempfile
import time
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

CONTROL_PLANE_DIR = Path(__file__).resolve().parents[1]

# Keep the default asyncio event loop policy on Windows: the Proactor loop is
# required for asyncio subprocesses (used by the Go runner E2E test). The
# loopback connection hiccups some hosts show are handled by fixture retries.

TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://nemesisx:nemesisx@127.0.0.1:5432/nemesisx_test",
)
TEST_ADMIN_DATABASE_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql+asyncpg://nemesisx:nemesisx@127.0.0.1:5432/postgres",
)
TEST_DB_NAME = TEST_DATABASE_URL.rsplit("/", 1)[-1].split("?", 1)[0]

# Must be set before importing application modules (Settings reads env vars).
os.environ["DATABASE_URL"] = TEST_DATABASE_URL
os.environ.setdefault("JWT_SECRET_KEY", "pytest-only-jwt-secret-key-0123456789abcdef")
# Milestone 2: isolated PKI and local evidence store per test session.
_TEST_TMP_ROOT = tempfile.mkdtemp(prefix="nemesisx-test-")
os.environ.setdefault("PKI_DIR", os.path.join(_TEST_TMP_ROOT, "pki"))
os.environ.setdefault("EVIDENCE_BACKEND", "local")
os.environ.setdefault("EVIDENCE_LOCAL_DIR", os.path.join(_TEST_TMP_ROOT, "evidence"))
# Milestone 4: in-memory event bus for tests (NATS tests connect explicitly).
os.environ.setdefault("EVENT_BUS", "memory")

import uuid  # noqa: E402
from types import SimpleNamespace  # noqa: E402

from app.core.config import Settings  # noqa: E402
from app.core.pki import get_pki  # noqa: E402
from app.domain.models import Base  # noqa: E402
from app.domain.services.runner_token_service import create_bootstrap_token  # noqa: E402
from app.events import new_memory_bus  # noqa: E402
from app.infra.db import get_engine, get_sessionmaker  # noqa: E402
from app.infra.evidence_store import LocalEvidenceStore  # noqa: E402
from app.infra.runner_grpc import start_control_plane_grpc  # noqa: E402
from app.infra.runner_hub import RunnerSessionHub  # noqa: E402
from app.main import create_app  # noqa: E402
from tests.helpers import create_workspace, register  # noqa: E402


async def _recreate_database() -> None:
    last_error: Exception | None = None
    for attempt in range(40):
        admin_engine = create_async_engine(
            TEST_ADMIN_DATABASE_URL, isolation_level="AUTOCOMMIT"
        )
        try:
            async with admin_engine.connect() as conn:
                await conn.execute(
                    text(
                        "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                        "WHERE datname = :name AND pid <> pg_backend_pid()"
                    ),
                    {"name": TEST_DB_NAME},
                )
                await conn.execute(text(f'DROP DATABASE IF EXISTS "{TEST_DB_NAME}"'))
                await conn.execute(text(f'CREATE DATABASE "{TEST_DB_NAME}"'))
            return
        except OSError as exc:
            # Windows loopback connects can transiently fail with WinError 52 /
            # WSAEADDRINUSE (10048) through Docker Desktop's port proxy; retry
            # with capped backoff (Linux CI connects on the first attempt).
            last_error = exc
            await asyncio.sleep(min(0.15 * (attempt + 1), 0.5))
        finally:
            await admin_engine.dispose()
    raise RuntimeError(f"could not reach PostgreSQL: {last_error}") from last_error


def _run_migrations() -> None:
    env = os.environ.copy()
    env["DATABASE_URL"] = TEST_DATABASE_URL
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=str(CONTROL_PLANE_DIR),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"alembic upgrade head failed on test database:\n{result.stdout}\n{result.stderr}"
        )


@pytest.fixture(scope="session", autouse=True)
def prepared_database() -> None:
    """Recreate the test database and apply all migrations once per session."""
    asyncio.run(_recreate_database())
    last_error: RuntimeError | None = None
    for attempt in range(10):
        try:
            _run_migrations()
            return
        except RuntimeError as exc:
            last_error = exc
            time.sleep(min(0.25 * (attempt + 1), 0.5))
    raise RuntimeError(f"could not migrate test database: {last_error}") from last_error


@pytest_asyncio.fixture()
async def _clean_database(prepared_database: None) -> AsyncIterator[None]:
    engine = get_engine(TEST_DATABASE_URL)
    table_names = ", ".join(f'"{table.name}"' for table in Base.metadata.sorted_tables)
    truncate_sql = text(f"TRUNCATE TABLE {table_names} RESTART IDENTITY CASCADE")

    # Windows + asyncio Proactor can sporadically fail a fresh loopback connect
    # with WinError 52; retrying with a disposed pool makes fixtures reliable.
    last_error: Exception | None = None
    for attempt in range(40):
        try:
            async with engine.begin() as conn:
                await conn.execute(truncate_sql)
            break
        except OSError as exc:  # pragma: no cover - environment-specific retry
            last_error = exc
            await engine.dispose()
            await asyncio.sleep(min(0.15 * (attempt + 1), 0.5))
    else:  # pragma: no cover
        raise RuntimeError(f"could not connect to test database: {last_error}") from last_error
    yield


@pytest_asyncio.fixture()
async def client(_clean_database: None) -> AsyncIterator[AsyncClient]:
    """Async HTTP client bound to a freshly built FastAPI app."""
    application = create_app(Settings())
    transport = ASGITransport(app=application)
    async with AsyncClient(transport=transport, base_url="http://testserver") as async_client:
        yield async_client


@pytest_asyncio.fixture()
async def db_session(_clean_database: None) -> AsyncIterator[AsyncSession]:
    """Direct async session for DB-level assertions and seeding."""
    factory = get_sessionmaker(TEST_DATABASE_URL)
    async with factory() as session:
        yield session


@pytest_asyncio.fixture()
async def grpc_env(client: AsyncClient, db_session: AsyncSession) -> AsyncIterator[SimpleNamespace]:
    """Running enrollment (TLS) + session (mTLS) gRPC servers on ephemeral ports."""
    admin_token, _ = await register(client, "grpc-admin@example.com")
    workspace = await create_workspace(client, admin_token, "gRPC Workspace")
    token, _ = await create_bootstrap_token(
        db_session, workspace_id=uuid.UUID(workspace["id"]), ttl_minutes=10
    )
    await db_session.commit()

    settings = Settings()
    pki = get_pki(
        settings.pki_dir,
        settings.runner_cert_ttl_days,
        tuple(settings.grpc_tls_extra_sans),
    )
    hub = RunnerSessionHub()
    store = LocalEvidenceStore(settings.evidence_local_dir)
    events = new_memory_bus(settings)
    endpoints = await start_control_plane_grpc(
        session_factory=get_sessionmaker(),
        pki=pki,
        hub=hub,
        evidence_store=store,
        host="127.0.0.1",
        enrollment_port=0,
        mtls_port=0,
        events=events,
    )
    env = SimpleNamespace(
        admin_token=admin_token,
        workspace_id=workspace["id"],
        token=token,
        settings=settings,
        pki=pki,
        hub=hub,
        store=store,
        endpoints=endpoints,
        events=events,
    )
    try:
        yield env
    finally:
        await endpoints.stop(grace=0.2)
