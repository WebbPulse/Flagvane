"""Keyed digests of targeting values, so a client snapshot can match values it never reveals.

A schema version 2 snapshot carries ``hash_salt``, and its targets and its ``eq`` and ``in``
clauses marked ``hashed`` list digests instead of raw values. A value's digest is the lowercase
hex HMAC-SHA256, keyed by the UTF-8 salt, of its type-tagged encoding: ``s:`` and the string,
``b:true`` or ``b:false``, or ``n:`` and the 16 hex digits of the number's IEEE 754 binary64
big-endian bits with negative zero read as zero. Strings are UTF-8 encoded with lone surrogates
replaced by U+FFFD. Values of different JSON types never share a digest, and numbers that
compare equal always do, so matching a digest is exactly the engine's scalar equality.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import struct
from typing import Final

from flagvane.evaluation.operators import is_number

DIGEST_PATTERN: Final = re.compile(r"[0-9a-f]{64}")
"""The shape of every digest: 64 lowercase hex digits."""

_REPLACEMENT_CHARACTER: Final = "\ufffd"
_SURROGATES: Final = re.compile(r"[\ud800-\udfff]")


def _utf8(text: str) -> bytes:
    """Encode a string as UTF-8 the way ``TextEncoder`` does.

    Args:
        text: The string.

    Returns:
        Its UTF-8 bytes, with lone surrogates replaced by U+FFFD.
    """
    return _SURROGATES.sub(_REPLACEMENT_CHARACTER, text).encode()


def _tagged(value: object) -> str | None:
    """Encode a scalar so that its JSON type is part of what is hashed.

    Args:
        value: The value.

    Returns:
        The tagged encoding, or ``None`` when the value is not a string, boolean or finite number.
    """
    if isinstance(value, bool):
        return "b:true" if value else "b:false"
    if isinstance(value, str):
        return f"s:{value}"
    if not is_number(value):
        return None
    try:
        number = float(value) + 0.0
    except OverflowError:
        return None
    return f"n:{struct.pack('>d', number).hex()}"


def value_digest(salt: str, value: object) -> str | None:
    """Digest one targeting value under a snapshot's salt.

    Args:
        salt: The snapshot's ``hash_salt``.
        value: A string, boolean or finite number.

    Returns:
        The lowercase hex digest, or ``None`` when the value cannot be hashed.
    """
    tagged = _tagged(value)
    if tagged is None:
        return None
    return hmac.new(_utf8(salt), _utf8(tagged), hashlib.sha256).hexdigest()


def is_digest(value: object) -> bool:
    """Report whether a value has the shape of a digest.

    Args:
        value: The candidate value.

    Returns:
        Whether it is a string of 64 lowercase hex digits.
    """
    return isinstance(value, str) and DIGEST_PATTERN.fullmatch(value) is not None
