"""User registration and credential verification."""

from __future__ import annotations

from datetime import UTC, datetime
from functools import lru_cache

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, UnauthorizedError
from app.core.security import hash_password, verify_password
from app.domain.models.identity import User

_DUMMY_PASSWORD = "not-a-real-password-timing-equalizer"


@lru_cache(maxsize=1)
def _dummy_hash() -> str:
    return hash_password(_DUMMY_PASSWORD)


def normalize_email(email: str) -> str:
    """Canonical lowercase email used for storage and lookups."""
    return email.strip().lower()


async def register_user(
    session: AsyncSession,
    *,
    email: str,
    password: str,
    display_name: str,
) -> User:
    """Create a user; the very first registered account becomes SYSTEM_ADMIN."""
    normalized = normalize_email(email)
    existing = await session.scalar(
        select(User.id).where(func.lower(User.email) == normalized)
    )
    if existing is not None:
        raise ConflictError("Email is already registered")

    user_count = await session.scalar(select(func.count()).select_from(User))
    user = User(
        email=normalized,
        password_hash=hash_password(password),
        display_name=display_name.strip(),
        is_system_admin=bool(user_count == 0),
        is_active=True,
    )
    session.add(user)
    await session.flush()
    await session.refresh(user)
    return user


async def authenticate_user(session: AsyncSession, *, email: str, password: str) -> User:
    """Verify credentials; always performs an Argon2 verify to reduce timing leaks."""
    normalized = normalize_email(email)
    user = await session.scalar(select(User).where(func.lower(User.email) == normalized))
    if user is None:
        verify_password(password, _dummy_hash())
        raise UnauthorizedError("Invalid email or password")
    if not verify_password(password, user.password_hash) or not user.is_active:
        raise UnauthorizedError("Invalid email or password")

    user.last_login_at = datetime.now(UTC)
    await session.flush()
    return user
