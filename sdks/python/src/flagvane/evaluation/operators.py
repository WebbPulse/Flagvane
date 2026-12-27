"""Clause operators: each turns a clause's values into a predicate over one attribute value."""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Final, TypeAlias, TypeGuard

from flagvane.evaluation.regex import MAX_SUBJECT_LENGTH, portable_source
from flagvane.evaluation.result import EvaluationError

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from flagvane.evaluation.result import ErrorCode

Scalar: TypeAlias = "str | bool | float"
SemVerKey: TypeAlias = "tuple[int, int, int, int, tuple[tuple[int, int, str], ...]]"

_SEMVER: Final = re.compile(
    r"(0|[1-9][0-9]*)(?:\.(0|[1-9][0-9]*))?(?:\.(0|[1-9][0-9]*))?"
    r"(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?"
    r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?",
    re.ASCII,
)
_TIMESTAMP: Final = re.compile(
    r"([0-9]{4})-([0-9]{2})-([0-9]{2})[Tt ]([0-9]{2}):([0-9]{2}):([0-9]{2})(?:\.([0-9]+))?([Zz]|[+-][0-9]{2}:[0-9]{2})",
    re.ASCII,
)
_MILLISECONDS_PER_SECOND: Final = 1000
_SECONDS_PER_MINUTE: Final = 60

_ORDERINGS: Final[dict[str, Callable[[int], bool]]] = {
    "eq": lambda sign: sign == 0,
    "lt": lambda sign: sign < 0,
    "lte": lambda sign: sign <= 0,
    "gt": lambda sign: sign > 0,
    "gte": lambda sign: sign >= 0,
    "before": lambda sign: sign < 0,
    "after": lambda sign: sign > 0,
}

_STRING_TESTS: Final[dict[str, Callable[[str, str], bool]]] = {
    "contains": lambda attribute, value: value in attribute,
    "starts_with": lambda attribute, value: attribute.startswith(value),
    "ends_with": lambda attribute, value: attribute.endswith(value),
}


@dataclass(frozen=True)
class SemVer:
    """A parsed semantic version; a missing minor or patch reads as zero.

    Attributes:
        major: The major version.
        minor: The minor version.
        patch: The patch version.
        prerelease: The dot-separated pre-release identifiers, empty for a release.
    """

    major: int
    minor: int
    patch: int
    prerelease: tuple[str, ...]

    def precedence(self) -> SemVerKey:
        """Return a key whose ordering is SemVer 2.0 precedence; build metadata is ignored.

        Returns:
            A tuple that sorts in version precedence order.
        """
        identifiers = tuple((0, int(part), "") if part.isdigit() else (1, 0, part) for part in self.prerelease)
        return (self.major, self.minor, self.patch, 0 if self.prerelease else 1, identifiers)


def parse_semver(value: object) -> SemVer | None:
    """Parse a semantic version string.

    Args:
        value: The candidate value.

    Returns:
        The parsed version, or ``None`` when the value is not a version string.
    """
    if not isinstance(value, str):
        return None
    match = _SEMVER.fullmatch(value)
    if match is None:
        return None
    major, minor, patch, prerelease = match.groups()
    return SemVer(
        major=int(major),
        minor=int(minor or 0),
        patch=int(patch or 0),
        prerelease=tuple(prerelease.split(".")) if prerelease else (),
    )


def parse_instant(value: object) -> float | None:
    """Parse a point in time as milliseconds since the Unix epoch.

    Args:
        value: An RFC 3339 timestamp with an offset, or a number of epoch milliseconds.

    Returns:
        Milliseconds since the epoch, or ``None`` when the value is not a point in time.
    """
    if is_number(value):
        return float(value)
    if not isinstance(value, str):
        return None
    match = _TIMESTAMP.fullmatch(value)
    if match is None:
        return None
    year, month, day, hour, minute, second, fraction, offset = match.groups()
    try:
        moment = datetime(int(year), int(month), int(day), int(hour), int(minute), int(second), tzinfo=_offset(offset))
    except ValueError:
        return None
    fraction_ms = float(f"0.{fraction}") * _MILLISECONDS_PER_SECOND if fraction else 0.0
    return int(moment.timestamp()) * _MILLISECONDS_PER_SECOND + fraction_ms


def _offset(text: str) -> timezone:
    """Convert an RFC 3339 offset to a timezone.

    Args:
        text: ``Z`` or ``+HH:MM`` or ``-HH:MM``.

    Returns:
        The fixed-offset timezone.

    Raises:
        ValueError: The offset is out of range.
    """
    if text in {"Z", "z"}:
        return timezone.utc
    minutes = int(text[1:3]) * _SECONDS_PER_MINUTE + int(text[4:6])
    return timezone(timedelta(minutes=-minutes if text[0] == "-" else minutes))


def is_number(value: object) -> TypeGuard[int | float]:
    """Report whether a value is a finite JSON number; booleans are not numbers.

    Args:
        value: The candidate value.

    Returns:
        Whether the value is a finite int or float.
    """
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _is_scalar(value: object) -> TypeGuard[Scalar]:
    """Report whether a value is a string, boolean or finite number.

    Args:
        value: The candidate value.

    Returns:
        Whether the value can be compared by ``eq`` and ``in``.
    """
    return isinstance(value, (str, bool)) or is_number(value)


def _scalar_equal(attribute: object, value: Scalar) -> bool:
    """Compare two JSON scalars without conflating booleans and numbers.

    Args:
        attribute: The context's attribute value.
        value: The clause value.

    Returns:
        Whether the values are equal and of the same JSON type.
    """
    if isinstance(attribute, bool) or isinstance(value, bool):
        return isinstance(attribute, bool) and isinstance(value, bool) and attribute == value
    if isinstance(value, str):
        return isinstance(attribute, str) and attribute == value
    return is_number(attribute) and attribute == value


def _sign(left: float, right: float) -> int:
    """Compare two numbers.

    Args:
        left: The attribute side.
        right: The clause side.

    Returns:
        -1, 0 or 1 as ``left`` is less than, equal to or greater than ``right``.
    """
    return (left > right) - (left < right)


def _key_sign(left: SemVerKey, right: SemVerKey) -> int:
    """Compare two version precedence keys.

    Args:
        left: The attribute side.
        right: The clause side.

    Returns:
        -1, 0 or 1 as ``left`` precedes, equals or follows ``right``.
    """
    return (left > right) - (left < right)


def _build_equality(op: str, values: Sequence[object], code: ErrorCode) -> Callable[[object], bool]:
    """Build the predicate for ``eq`` and ``in``.

    Args:
        op: ``eq``, which takes exactly one value, or ``in``.
        values: The clause values; each must be a string, boolean or finite number.
        code: The error code for malformed values.

    Returns:
        A predicate true when the attribute equals any value.

    Raises:
        EvaluationError: The values are malformed.
    """
    scalars: list[Scalar] = []
    for value in values:
        if not _is_scalar(value):
            raise EvaluationError(code)
        scalars.append(value)
    if op == "eq" and len(scalars) != 1:
        raise EvaluationError(code)
    return lambda attribute: any(_scalar_equal(attribute, value) for value in scalars)


def _strings(values: Sequence[object], code: ErrorCode) -> list[str]:
    """Require every clause value to be a string.

    Args:
        values: The clause values.
        code: The error code for malformed values.

    Returns:
        The values as strings.

    Raises:
        EvaluationError: A value is not a string.
    """
    strings: list[str] = []
    for value in values:
        if not isinstance(value, str):
            raise EvaluationError(code)
        strings.append(value)
    return strings


def _build_string_test(op: str, values: Sequence[object], code: ErrorCode) -> Callable[[object], bool]:
    """Build the predicate for ``contains``, ``starts_with`` and ``ends_with``.

    Args:
        op: The operator.
        values: The clause values; each must be a string.
        code: The error code for malformed values.

    Returns:
        A predicate true when a string attribute passes the test for any value.

    Raises:
        EvaluationError: The values are malformed.
    """
    strings = _strings(values, code)
    test = _STRING_TESTS[op]
    return lambda attribute: isinstance(attribute, str) and any(test(attribute, value) for value in strings)


def _refused(pattern: str, code: ErrorCode) -> EvaluationError:
    """Build the error that names a refused ``matches`` pattern.

    Args:
        pattern: The pattern as written in the flag.
        code: The error code to report.

    Returns:
        The error, whose message is the same in every SDK.
    """
    quoted = json.dumps(pattern, ensure_ascii=False).encode("utf-8", "backslashreplace").decode()
    return EvaluationError(code, f"matches pattern {quoted} is outside the portable dialect or too slow to search")


def _compile(pattern: str, code: ErrorCode) -> re.Pattern[str]:
    """Compile a ``matches`` pattern in the portable dialect.

    Args:
        pattern: The pattern.
        code: The error code when it is outside the portable dialect.

    Returns:
        The compiled pattern, with ASCII shorthands and ``.`` matching any character.

    Raises:
        EvaluationError: The pattern is outside the portable dialect or does not compile.
    """
    source = portable_source(pattern)
    if source is None:
        raise _refused(pattern, code)
    try:
        return re.compile(source, re.ASCII | re.DOTALL)
    except re.error as error:
        raise _refused(pattern, code) from error


def _build_matches(_op: str, values: Sequence[object], code: ErrorCode) -> Callable[[object], bool]:
    """Build the predicate for ``matches``, an unanchored regular expression search.

    Args:
        _op: The operator.
        values: The clause values; each must be a valid pattern.
        code: The error code for malformed values.

    Returns:
        A predicate true when a string attribute contains a match for any pattern. It is false for an
        attribute longer than ``MAX_SUBJECT_LENGTH`` code points, which is never searched.

    Raises:
        EvaluationError: A pattern is not a string or is outside the portable dialect.
    """
    patterns = [_compile(value, code) for value in _strings(values, code)]
    return lambda attribute: (
        isinstance(attribute, str)
        and len(attribute) <= MAX_SUBJECT_LENGTH
        and any(pattern.search(attribute) is not None for pattern in patterns)
    )


def _build_numeric(op: str, values: Sequence[object], code: ErrorCode) -> Callable[[object], bool]:
    """Build the predicate for ``lt``, ``lte``, ``gt`` and ``gte``.

    Args:
        op: The operator.
        values: The clause values; each must be a finite number.
        code: The error code for malformed values.

    Returns:
        A predicate true when a numeric attribute compares as required with any value.

    Raises:
        EvaluationError: A value is not a finite number.
    """
    numbers: list[float] = []
    for value in values:
        if not is_number(value):
            raise EvaluationError(code)
        numbers.append(float(value))
    ordering = _ORDERINGS[op]
    return lambda attribute: (
        is_number(attribute) and any(ordering(_sign(float(attribute), number)) for number in numbers)
    )


def _build_semver(op: str, values: Sequence[object], code: ErrorCode) -> Callable[[object], bool]:
    """Build the predicate for the ``semver_*`` operators.

    Args:
        op: The operator.
        values: The clause values; each must be a semantic version string.
        code: The error code for malformed values.

    Returns:
        A predicate true when a version attribute compares as required with any value.

    Raises:
        EvaluationError: A value is not a semantic version.
    """
    keys: list[SemVerKey] = []
    for value in values:
        version = parse_semver(value)
        if version is None:
            raise EvaluationError(code)
        keys.append(version.precedence())
    ordering = _ORDERINGS[op.removeprefix("semver_")]

    def predicate(attribute: object) -> bool:
        """Test one attribute value.

        Args:
            attribute: The context's attribute value.

        Returns:
            Whether the attribute is a version that compares as required with any value.
        """
        version = parse_semver(attribute)
        if version is None:
            return False
        key = version.precedence()
        return any(ordering(_key_sign(key, other)) for other in keys)

    return predicate


def _build_temporal(op: str, values: Sequence[object], code: ErrorCode) -> Callable[[object], bool]:
    """Build the predicate for ``before`` and ``after``.

    Args:
        op: The operator.
        values: The clause values; each must be an RFC 3339 timestamp or epoch milliseconds.
        code: The error code for malformed values.

    Returns:
        A predicate true when a time attribute is strictly before or after any value.

    Raises:
        EvaluationError: A value is not a point in time.
    """
    instants: list[float] = []
    for value in values:
        instant = parse_instant(value)
        if instant is None:
            raise EvaluationError(code)
        instants.append(instant)
    ordering = _ORDERINGS[op]

    def predicate(attribute: object) -> bool:
        """Test one attribute value.

        Args:
            attribute: The context's attribute value.

        Returns:
            Whether the attribute is a point in time ordered as required against any value.
        """
        instant = parse_instant(attribute)
        if instant is None:
            return False
        return any(ordering(_sign(instant, other)) for other in instants)

    return predicate


_BUILDERS: Final[dict[str, Callable[[str, Sequence[object], ErrorCode], Callable[[object], bool]]]] = {
    "eq": _build_equality,
    "in": _build_equality,
    "contains": _build_string_test,
    "starts_with": _build_string_test,
    "ends_with": _build_string_test,
    "matches": _build_matches,
    "lt": _build_numeric,
    "lte": _build_numeric,
    "gt": _build_numeric,
    "gte": _build_numeric,
    "semver_eq": _build_semver,
    "semver_lt": _build_semver,
    "semver_lte": _build_semver,
    "semver_gt": _build_semver,
    "semver_gte": _build_semver,
    "before": _build_temporal,
    "after": _build_temporal,
}


def build_predicate(op: str, values: Sequence[object], code: ErrorCode) -> Callable[[object], bool]:
    """Turn an attribute operator and its values into a predicate over one attribute value.

    Args:
        op: The operator; ``segment_match`` is not an attribute operator.
        values: The clause values.
        code: The error code to raise when the operator or values are malformed.

    Returns:
        A predicate over a single, non-list attribute value.

    Raises:
        EvaluationError: The operator is unknown or the values are malformed.
    """
    builder = _BUILDERS.get(op)
    if builder is None:
        raise EvaluationError(code)
    return builder(op, values, code)
