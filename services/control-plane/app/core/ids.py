"""UUIDv7 generation (RFC 9562) used for all primary keys."""

from __future__ import annotations

import os
import time
import uuid

_MS_MASK = (1 << 48) - 1
_RAND_A_MASK = 0x0FFF
_RAND_B_MASK = (1 << 62) - 1


def uuid7() -> uuid.UUID:
    """Return a time-ordered UUIDv7: 48-bit unix ms + version 7 + random bits."""
    unix_ms = (time.time_ns() // 1_000_000) & _MS_MASK
    raw = os.urandom(10)
    rand_a = int.from_bytes(raw[:2], "big") & _RAND_A_MASK
    rand_b = int.from_bytes(raw[2:], "big") & _RAND_B_MASK

    value = unix_ms << 80
    value |= 0x7 << 76  # version 7
    value |= rand_a << 64
    value |= 0b10 << 62  # RFC 9562 variant
    value |= rand_b
    return uuid.UUID(int=value)


def uuid7_str() -> str:
    """Return a UUIDv7 as a canonical lowercase string."""
    return str(uuid7())
