"""Application-level encryption for Secret Vault values (AES-256-GCM).

Ciphertexts are stored as ``enc:v1:<base64url(nonce || ciphertext || tag)>``
where the nonce is a fresh 96-bit random value per encryption. The prefix
carries the scheme version so a future key rotation or algorithm change can
re-encrypt lazily.
"""

from __future__ import annotations

import base64
import binascii
import os
from functools import lru_cache

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

ENC_PREFIX = "enc:v1:"
_NONCE_BYTES = 12
_AAD = b"nemesisx:vault:v1"


class VaultCryptoError(Exception):
    """Raised when ciphertext is malformed, tampered with, or not decryptable."""


def decode_master_key(master_key_b64: str) -> bytes:
    """Decode and validate a base64-encoded 32-byte AES-256 key."""
    try:
        raw = base64.b64decode(master_key_b64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise VaultCryptoError("master key is not valid base64") from exc
    if len(raw) != 32:
        raise VaultCryptoError("master key must decode to exactly 32 bytes")
    return raw


class VaultCipher:
    """Symmetric AEAD helper bound to one 32-byte master key."""

    def __init__(self, master_key_b64: str) -> None:
        self._aead = AESGCM(decode_master_key(master_key_b64))

    def encrypt(self, plaintext: str) -> str:
        """Encrypt a UTF-8 string into the ``enc:v1:`` storage format."""
        nonce = os.urandom(_NONCE_BYTES)
        ciphertext = self._aead.encrypt(nonce, plaintext.encode("utf-8"), _AAD)
        payload = base64.urlsafe_b64encode(nonce + ciphertext).decode("ascii")
        return f"{ENC_PREFIX}{payload}"

    def decrypt(self, token: str) -> str:
        """Decrypt an ``enc:v1:`` token, raising VaultCryptoError on tampering."""
        if not token.startswith(ENC_PREFIX):
            raise VaultCryptoError("ciphertext is missing the enc:v1: prefix")
        encoded = token[len(ENC_PREFIX) :]
        try:
            raw = base64.urlsafe_b64decode(encoded.encode("ascii"))
        except (binascii.Error, ValueError, UnicodeEncodeError) as exc:
            raise VaultCryptoError("ciphertext is not valid base64url") from exc
        if len(raw) < _NONCE_BYTES + 16:
            raise VaultCryptoError("ciphertext is truncated")

        nonce, ciphertext = raw[:_NONCE_BYTES], raw[_NONCE_BYTES:]
        try:
            plaintext = self._aead.decrypt(nonce, ciphertext, _AAD)
        except InvalidTag as exc:
            raise VaultCryptoError("ciphertext failed authentication") from exc
        try:
            return plaintext.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise VaultCryptoError("plaintext is not valid UTF-8") from exc

    def is_encrypted(self, token: str) -> bool:
        """Return True when the value carries the ``enc:v1:`` envelope prefix."""
        return token.startswith(ENC_PREFIX)


@lru_cache(maxsize=4)
def _cipher_for(master_key_b64: str) -> VaultCipher:
    return VaultCipher(master_key_b64)


def get_vault_cipher(master_key_b64: str) -> VaultCipher:
    """Return a cached cipher instance for the given master key."""
    return _cipher_for(master_key_b64)
