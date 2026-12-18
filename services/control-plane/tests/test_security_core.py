"""Unit tests for UUIDv7, Argon2id, JWT, AES-GCM, RBAC and redaction."""

from __future__ import annotations

import base64
import os
import time
import uuid
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from pydantic import ValidationError

from app.core.config import (
    DEV_JWT_SECRET,
    DEV_VAULT_MASTER_KEY,
    Settings,
)
from app.core.crypto import (
    ENC_PREFIX,
    VaultCipher,
    VaultCryptoError,
    decode_master_key,
)
from app.core.ids import uuid7
from app.core.rbac import (
    ALL_PERMISSIONS,
    Permission,
    Role,
    has_permission,
    permissions_for,
)
from app.core.security import (
    TokenError,
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)
from app.domain.services.audit_service import redact_snapshot

TEST_KEY_B64 = base64.b64encode(b"0123456789abcdef0123456789abcdef").decode()
OTHER_KEY_B64 = base64.b64encode(b"fedcba9876543210fedcba9876543210").decode()


# ---------------------------------------------------------------------------
# UUIDv7
# ---------------------------------------------------------------------------
def test_uuid7_version_variant_and_timestamp() -> None:
    before_ms = time.time_ns() // 1_000_000
    generated = uuid7()
    after_ms = time.time_ns() // 1_000_000

    assert generated.version == 7
    assert generated.variant == uuid.RFC_4122
    embedded_ms = generated.int >> 80
    assert before_ms - 1 <= embedded_ms <= after_ms + 1


def test_uuid7_is_unique() -> None:
    ids = {uuid7() for _ in range(2000)}
    assert len(ids) == 2000


# ---------------------------------------------------------------------------
# Argon2id
# ---------------------------------------------------------------------------
def test_argon2id_hash_and_verify() -> None:
    hashed = hash_password("CorrectHorse!42")
    assert hashed.startswith("$argon2id$")
    assert "CorrectHorse!42" not in hashed
    assert verify_password("CorrectHorse!42", hashed) is True
    assert verify_password("wrong-password", hashed) is False


def test_argon2id_uses_unique_salts() -> None:
    first = hash_password("same-password")
    second = hash_password("same-password")
    assert first != second
    assert verify_password("same-password", first)
    assert verify_password("same-password", second)


def test_verify_password_rejects_empty_and_garbage() -> None:
    assert verify_password("", "") is False
    assert verify_password("x", "not-a-hash") is False


# ---------------------------------------------------------------------------
# JWT
# ---------------------------------------------------------------------------
def test_jwt_roundtrip() -> None:
    user_id = uuid7()
    token, expires_in = create_access_token(user_id, "alice@example.com")
    payload = decode_access_token(token)

    assert expires_in == 86400
    assert payload.user_id == user_id
    assert payload.email == "alice@example.com"
    assert payload.token_id


def test_jwt_rejects_expired_token() -> None:
    past = datetime.now(UTC) - timedelta(hours=25)
    token, _ = create_access_token(uuid7(), "old@example.com", now=past)
    with pytest.raises(TokenError, match="expired"):
        decode_access_token(token)


def test_jwt_rejects_tampered_and_foreign_tokens() -> None:
    token, _ = create_access_token(uuid7(), "alice@example.com")
    with pytest.raises(TokenError):
        decode_access_token(token + "x")

    forged = jwt.encode(
        {"sub": str(uuid7()), "exp": int(time.time()) + 600, "iat": int(time.time())},
        "another-secret-key-0123456789abcdef",
        algorithm="HS256",
    )
    with pytest.raises(TokenError):
        decode_access_token(forged)


def test_jwt_rejects_wrong_token_type() -> None:
    settings = Settings()
    claims = {
        "sub": str(uuid7()),
        "exp": int(time.time()) + 600,
        "iat": int(time.time()),
        "iss": settings.jwt_issuer,
        "typ": "refresh",
    }
    token = jwt.encode(claims, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)
    with pytest.raises(TokenError, match="token type"):
        decode_access_token(token)


# ---------------------------------------------------------------------------
# AES-256-GCM Vault Cipher
# ---------------------------------------------------------------------------
def test_aes_gcm_roundtrip_and_prefix() -> None:
    cipher = VaultCipher(TEST_KEY_B64)
    plaintext = '{"api_key":"sk-live-secret","note":"中文密钥"}'
    token = cipher.encrypt(plaintext)

    assert token.startswith(ENC_PREFIX)
    assert "sk-live-secret" not in token
    assert cipher.is_encrypted(token)
    assert cipher.decrypt(token) == plaintext


def test_aes_gcm_uses_fresh_nonce_per_encryption() -> None:
    cipher = VaultCipher(TEST_KEY_B64)
    first = cipher.encrypt("same-plaintext")
    second = cipher.encrypt("same-plaintext")
    assert first != second
    assert cipher.decrypt(first) == cipher.decrypt(second) == "same-plaintext"


def test_aes_gcm_rejects_tampered_ciphertext() -> None:
    cipher = VaultCipher(TEST_KEY_B64)
    token = cipher.encrypt("sensitive")
    raw = bytearray(base64.urlsafe_b64decode(token[len(ENC_PREFIX) :].encode()))
    raw[-1] ^= 0x01
    tampered = ENC_PREFIX + base64.urlsafe_b64encode(bytes(raw)).decode()

    with pytest.raises(VaultCryptoError, match="authentication"):
        cipher.decrypt(tampered)


def test_aes_gcm_rejects_wrong_key_and_bad_format() -> None:
    token = VaultCipher(TEST_KEY_B64).encrypt("sensitive")
    with pytest.raises(VaultCryptoError):
        VaultCipher(OTHER_KEY_B64).decrypt(token)

    cipher = VaultCipher(TEST_KEY_B64)
    with pytest.raises(VaultCryptoError, match="prefix"):
        cipher.decrypt("plain-text")
    with pytest.raises(VaultCryptoError):
        cipher.decrypt(ENC_PREFIX + "!!!not-base64!!!")
    with pytest.raises(VaultCryptoError, match="truncated"):
        cipher.decrypt(ENC_PREFIX + base64.urlsafe_b64encode(b"short").decode())


def test_decode_master_key_length_validation() -> None:
    assert len(decode_master_key(TEST_KEY_B64)) == 32
    with pytest.raises(VaultCryptoError):
        decode_master_key(base64.b64encode(os.urandom(16)).decode())


def test_settings_reject_invalid_master_key() -> None:
    with pytest.raises(ValidationError):
        Settings(vault_master_key="not-base64!!", _env_file=None)


def test_settings_block_dev_secrets_in_production() -> None:
    with pytest.raises(ValidationError, match="JWT_SECRET_KEY|VAULT_MASTER_KEY"):
        Settings(
            app_env="production",
            jwt_secret_key=DEV_JWT_SECRET,
            vault_master_key=DEV_VAULT_MASTER_KEY,
            _env_file=None,
        )

    with pytest.raises(ValidationError, match="VAULT_MASTER_KEY"):
        Settings(
            app_env="production",
            jwt_secret_key="prod-secret-key-0123456789abcdef",
            vault_master_key=DEV_VAULT_MASTER_KEY,
            _env_file=None,
        )

    production = Settings(
        app_env="production",
        jwt_secret_key="prod-secret-key-0123456789abcdef",
        vault_master_key=TEST_KEY_B64,
        _env_file=None,
    )
    assert production.vault_master_key == TEST_KEY_B64


# ---------------------------------------------------------------------------
# RBAC
# ---------------------------------------------------------------------------
OWNER = Role.WORKSPACE_OWNER
OPERATOR = Role.REDTEAM_OPERATOR
AUDITOR = Role.SECURITY_AUDITOR
ADMIN = Role.SYSTEM_ADMIN


@pytest.mark.parametrize(
    ("permission", "allowed"),
    [
        (Permission.WORKSPACE_MANAGE_MEMBERS, {OWNER}),
        (Permission.ENGAGEMENT_CREATE_AND_RUN, {OWNER, OPERATOR}),
        (Permission.ENGAGEMENT_SWITCH_ACTIVE_MODE, {OWNER, OPERATOR}),
        (Permission.ENGAGEMENT_FORK_BRANCH, {OWNER, OPERATOR}),
        (Permission.FINDING_TRIAGE_STATUS, {OWNER, OPERATOR}),
        (Permission.PLAYBOOK_EXECUTE_RETEST, {OWNER, OPERATOR}),
        (Permission.EVIDENCE_EXPORT_RAW, {OWNER, OPERATOR, AUDITOR}),
        (Permission.VAULT_MANAGE_SECRETS, {OWNER}),
    ],
)
def test_doc_permission_matrix(permission: Permission, allowed: set[Role]) -> None:
    for role in (OWNER, OPERATOR, AUDITOR):
        assert has_permission(role, permission) is (role in allowed), (role, permission)
    assert has_permission(ADMIN, permission) is True


def test_owner_has_all_permissions_and_admin_bypasses() -> None:
    assert permissions_for(OWNER) == ALL_PERMISSIONS
    for permission in Permission:
        assert has_permission(ADMIN, permission) is True


def test_auditor_is_strictly_read_only() -> None:
    for permission in (
        Permission.WORKSPACE_UPDATE,
        Permission.WORKSPACE_DELETE,
        Permission.WORKSPACE_MANAGE_MEMBERS,
        Permission.ASSET_WRITE,
        Permission.VAULT_MANAGE_SECRETS,
        Permission.ENGAGEMENT_CREATE_AND_RUN,
    ):
        assert has_permission(AUDITOR, permission) is False
    for permission in (
        Permission.WORKSPACE_READ,
        Permission.MEMBER_READ,
        Permission.AUDIT_READ,
        Permission.ASSET_READ,
        Permission.EVIDENCE_EXPORT_RAW,
    ):
        assert has_permission(AUDITOR, permission) is True


# ---------------------------------------------------------------------------
# Audit snapshot redaction
# ---------------------------------------------------------------------------
def test_redact_snapshot_masks_sensitive_keys_recursively() -> None:
    snapshot = {
        "name": "prod-key",
        "api_key": "sk-123",
        "nested": {
            "password": "p@ss",
            "authorization": "Bearer xyz",
            "target_token": "tok",
            "safe": "visible",
        },
        "items": [{"webhook_secret": "whsec", "label": "keep"}],
    }
    redacted = redact_snapshot(snapshot)

    assert redacted["name"] == "prod-key"
    assert redacted["api_key"] == "***"
    assert redacted["nested"]["password"] == "***"
    assert redacted["nested"]["authorization"] == "***"
    assert redacted["nested"]["target_token"] == "***"
    assert redacted["nested"]["safe"] == "visible"
    assert redacted["items"][0]["webhook_secret"] == "***"
    assert redacted["items"][0]["label"] == "keep"
