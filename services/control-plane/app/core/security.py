"""Argon2id password hashing and HS256 JWT issuance/verification."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import jwt
from argon2 import PasswordHasher as Argon2PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from app.core.config import get_settings

# OWASP-recommended Argon2id parameters (64 MiB, 3 iterations, 4 lanes).
_hasher = Argon2PasswordHasher(
    time_cost=3,
    memory_cost=65536,
    parallelism=4,
    hash_len=32,
    salt_len=16,
)

TOKEN_TYPE = "access"


class TokenError(Exception):
    """Raised when a bearer token is missing, malformed, expired or forged."""


def hash_password(password: str) -> str:
    """Hash a plaintext password with Argon2id."""
    if not password:
        raise ValueError("password must not be empty")
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    """Constant-time verification of a password against an Argon2id hash."""
    if not password or not password_hash:
        return False
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


@dataclass(frozen=True, slots=True)
class AccessTokenPayload:
    """Decoded claims of an access token."""

    user_id: uuid.UUID
    email: str
    expires_at: datetime
    token_id: str


def create_access_token(
    user_id: uuid.UUID,
    email: str,
    *,
    now: datetime | None = None,
) -> tuple[str, int]:
    """Issue a signed access token, returning ``(token, expires_in_seconds)``."""
    settings = get_settings()
    issued_at = now or datetime.now(UTC)
    lifetime = timedelta(minutes=settings.access_token_expire_minutes)
    expires_at = issued_at + lifetime
    claims = {
        "sub": str(user_id),
        "email": email,
        "iat": int(issued_at.timestamp()),
        "exp": int(expires_at.timestamp()),
        "iss": settings.jwt_issuer,
        "typ": TOKEN_TYPE,
        "jti": str(uuid.uuid4()),
    }
    token = jwt.encode(claims, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)
    return token, int(lifetime.total_seconds())


def decode_access_token(token: str) -> AccessTokenPayload:
    """Verify signature, issuer, expiry and type; return typed claims."""
    settings = get_settings()
    try:
        claims = jwt.decode(
            token,
            settings.jwt_secret_key,
            algorithms=[settings.jwt_algorithm],
            issuer=settings.jwt_issuer,
            options={"require": ["sub", "exp", "iat", "iss"], "verify_aud": False},
        )
    except jwt.ExpiredSignatureError as exc:
        raise TokenError("token has expired") from exc
    except jwt.InvalidTokenError as exc:
        raise TokenError("token is invalid") from exc

    if claims.get("typ") != TOKEN_TYPE:
        raise TokenError("unexpected token type")

    try:
        user_id = uuid.UUID(str(claims["sub"]))
        expires_at = datetime.fromtimestamp(int(claims["exp"]), tz=UTC)
    except (ValueError, KeyError, TypeError, OverflowError) as exc:
        raise TokenError("token claims are malformed") from exc

    return AccessTokenPayload(
        user_id=user_id,
        email=str(claims.get("email", "")),
        expires_at=expires_at,
        token_id=str(claims.get("jti", "")),
    )
