"""Async SQLAlchemy engine/session management for the control plane."""

from __future__ import annotations

from collections.abc import AsyncIterator
from functools import lru_cache

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import get_settings

_ENGINES: list[AsyncEngine] = []


@lru_cache(maxsize=4)
def _engine_for(url: str) -> AsyncEngine:
    engine = create_async_engine(url, pool_pre_ping=True, pool_size=10, max_overflow=20)
    _ENGINES.append(engine)
    return engine


@lru_cache(maxsize=4)
def _sessionmaker_for(url: str) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(
        bind=_engine_for(url),
        expire_on_commit=False,
        autoflush=False,
    )


def get_engine(database_url: str | None = None) -> AsyncEngine:
    """Return a cached async engine for the given (or configured) database URL."""
    return _engine_for(database_url or get_settings().database_url)


def get_sessionmaker(database_url: str | None = None) -> async_sessionmaker[AsyncSession]:
    """Return a cached async session factory for the database URL."""
    return _sessionmaker_for(database_url or get_settings().database_url)


async def get_db() -> AsyncIterator[AsyncSession]:
    """FastAPI dependency: one transaction-scoped session per request.

    Commits on success, rolls back on any exception so that domain mutations
    and their audit log rows are committed atomically.
    """
    factory = get_sessionmaker()
    async with factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def dispose_engines() -> None:
    """Dispose all cached engines (used on shutdown and in tests)."""
    for engine in _ENGINES:
        await engine.dispose()
    _ENGINES.clear()
    _sessionmaker_for.cache_clear()
    _engine_for.cache_clear()
