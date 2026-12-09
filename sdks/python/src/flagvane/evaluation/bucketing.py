"""Deterministic percentage bucketing shared by every Flagvane implementation."""

from __future__ import annotations

import hashlib
from typing import Final

BUCKET_COUNT: Final = 100_000
_HEX_DIGITS: Final = 15


def bucket(flag_key: str, salt: str, bucket_by_value: str) -> int:
    """Assign a context to one of 100000 buckets.

    The bucket is the first 15 hex digits of ``sha1("{flag_key}.{salt}.{bucket_by_value}")``
    read as an integer, modulo 100000.

    Args:
        flag_key: The flag's key.
        salt: The flag's salt in this environment.
        bucket_by_value: The context value being bucketed, such as its targeting key.

    Returns:
        A bucket from 0 to 99999 inclusive.
    """
    digest = hashlib.sha1(f"{flag_key}.{salt}.{bucket_by_value}".encode(), usedforsecurity=False).hexdigest()
    return int(digest[:_HEX_DIGITS], 16) % BUCKET_COUNT
