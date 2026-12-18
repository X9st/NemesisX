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
import time
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

CONTROL_PLANE_DIR = Path(__file__).resolve().parents[1]

# On Windows the default Proactor loop sporadically raises WinError 52 on
# fresh loopback connections after a container port reconnect; the selector
# loop is stable for local PostgreSQL integration tests.
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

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

from app.core.config import Settings  # noqa: E402
from app.domain.models import Base  # noqa: E402
from app.infra.db import get_engine, get_sessionmaker  # noqa: E402
from app.main import create_app  # noqa: E402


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
