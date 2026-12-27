"""The config snapshot: every flag and segment of one project environment, as the SDK receives it.

The wire format is specified by ``spec/snapshot/schema.json``. Parsing checks the envelope only;
each flag and segment is validated by the evaluation engine when it is first evaluated, so one
malformed flag yields an ``ERROR`` result for that flag without discarding the rest of the snapshot.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from collections.abc import Mapping

SCHEMA_VERSION: Final = 2
"""The newest wire format version this SDK reads."""

SUPPORTED_SCHEMA_VERSIONS: Final = frozenset({1, 2})
"""Every wire format version this SDK reads; version 2 adds ``hash_salt`` and hashed values."""


class SnapshotError(ValueError):
    """Raised when a snapshot document is not valid JSON or its envelope is malformed."""


@dataclass(frozen=True)
class Snapshot:
    """A parsed config snapshot.

    Attributes:
        version: The environment's config version; it increases with every published change.
        project: The project key.
        environment: The environment key.
        flags: Flag configs keyed by flag key, in the shape the engine consumes.
        segments: Segment configs keyed by segment key, in the shape the engine consumes.
        hash_salt: The salt hashed targets and clauses are matched under; ``None`` before
            schema version 2.
    """

    version: int
    project: str
    environment: str
    flags: Mapping[str, Mapping[str, object]]
    segments: Mapping[str, Mapping[str, object]]
    hash_salt: str | None = None


def _object(value: object, where: str) -> dict[str, object]:
    """Require a JSON object.

    Args:
        value: The decoded value.
        where: Where the value sits in the document, for the error message.

    Returns:
        The object with its keys typed as strings.

    Raises:
        SnapshotError: When the value is not an object.
    """
    if not isinstance(value, dict):
        message = f"{where} must be a JSON object"
        raise SnapshotError(message)
    return {str(key): item for key, item in value.items()}


def _keyed_objects(value: object, where: str) -> dict[str, Mapping[str, object]]:
    """Require an object whose members are objects whose ``key`` equals their member name.

    Args:
        value: The decoded ``flags`` or ``segments`` member.
        where: The member's name, for the error message.

    Returns:
        The member objects keyed by name.

    Raises:
        SnapshotError: When the value or one of its members is not an object, or a ``key`` disagrees.
    """
    members: dict[str, Mapping[str, object]] = {}
    for name, item in _object(value, where).items():
        member = _object(item, f"{where}.{name}")
        if member.get("key", name) != name:
            message = f"{where}.{name}.key must equal its member name"
            raise SnapshotError(message)
        members[name] = member
    return members


def _text(document: Mapping[str, object], name: str) -> str:
    """Read a required non-empty string member.

    Args:
        document: The snapshot object.
        name: The member name.

    Returns:
        The string.

    Raises:
        SnapshotError: When the member is missing, empty or not a string.
    """
    value = document.get(name)
    if not isinstance(value, str) or not value:
        message = f"{name} must be a non-empty string"
        raise SnapshotError(message)
    return value


def _count(document: Mapping[str, object], name: str) -> int:
    """Read a required non-negative integer member.

    Args:
        document: The snapshot object.
        name: The member name.

    Returns:
        The integer.

    Raises:
        SnapshotError: When the member is missing, negative or not an integer.
    """
    value = document.get(name)
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        message = f"{name} must be a non-negative integer"
        raise SnapshotError(message)
    return value


def parse_snapshot(body: bytes | str) -> Snapshot:
    """Parse a snapshot document.

    Args:
        body: The document as served, UTF-8 encoded or already decoded.

    Returns:
        The snapshot.

    Raises:
        SnapshotError: When the document is not JSON, its envelope is malformed, or its
            ``schema_version`` is one this SDK does not understand.
    """
    try:
        decoded: object = json.loads(body)
    except ValueError as error:
        message = "snapshot is not valid JSON"
        raise SnapshotError(message) from error
    document = _object(decoded, "snapshot")
    schema_version = _count(document, "schema_version")
    if schema_version not in SUPPORTED_SCHEMA_VERSIONS:
        message = f"unsupported schema_version {schema_version}; this SDK reads 1 to {SCHEMA_VERSION}"
        raise SnapshotError(message)
    return Snapshot(
        version=_count(document, "version"),
        project=_text(document, "project"),
        environment=_text(document, "environment"),
        flags=_keyed_objects(document.get("flags"), "flags"),
        segments=_keyed_objects(document.get("segments"), "segments"),
        hash_salt=_text(document, "hash_salt") if schema_version >= SCHEMA_VERSION else None,
    )
