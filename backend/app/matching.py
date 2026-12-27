"""Bounded ``matches`` evaluation for the API's copy of the SDK engine.

The API runs the published ``flagvane`` engine, whose ``matches`` operator searches with Python
``re``. A backtracking search can take exponential time on a nested quantifier such as ``(a+)+``
and polynomial time on adjacent ones such as ``a*a*a*$``, and either pins the shared API Lambda.
This module swaps the engine's predicate builder for one that, for ``matches`` only, refuses the
nested shapes outright and searches with the ``regex`` package under one time budget per
evaluation. A clause whose search overruns the budget fails with the clause's malformed code, so
the evaluation answers ``ERROR`` with ``MALFORMED_FLAG`` instead of hanging. Every other operator,
and the validation of every ``matches`` operand, is still the engine's own.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Final

import regex
from flagvane.evaluation import ErrorCode, model
from flagvane.evaluation.operators import build_predicate
from flagvane.evaluation.regex import portable_source
from flagvane.evaluation.result import EvaluationError

MATCH_BUDGET_SECONDS: Final = 0.05
"""The most time all ``matches`` searches of one evaluation may take together."""

MAX_PATTERN_LENGTH: Final = 1024
"""The most code points a ``matches`` pattern may hold."""

_REPEATING: Final = frozenset("*+")
_QUANTIFIER_STARTS: Final = frozenset("*+?{")
_FLAGS: Final = regex.ASCII | regex.DOTALL

_deadline: ContextVar[float | None] = ContextVar("matches_deadline", default=None)

Predicate = Callable[[object], bool]


def _quantifier_end(pattern: str, index: int) -> tuple[int | None, int]:
    """Read a quantifier that the portable dialect has already accepted.

    Args:
        pattern: The pattern.
        index: Where the quantifier starts.

    Returns:
        The quantifier's upper bound, ``None`` when it has none, and the index after it and its
        optional lazy marker.
    """
    char = pattern[index]
    high: int | None = 1
    end = index + 1
    if char in _REPEATING:
        high = None
    elif char == "{":
        close = pattern.index("}", index)
        low, comma, upper = pattern[index + 1 : close].partition(",")
        high = int(low) if not comma else int(upper) if upper else None
        end = close + 1
    if end < len(pattern) and pattern[end] == "?":
        end += 1
    return high, end


def _class_end(pattern: str, index: int) -> int:
    """Find the end of a character class that the portable dialect has already accepted.

    Args:
        pattern: The pattern.
        index: Where the class's opening bracket is.

    Returns:
        The index after its closing bracket.
    """
    cursor = index + 1
    while pattern[cursor] != "]":
        cursor += 2 if pattern[cursor] == "\\" else 1
    return cursor + 1


def _atom_end(pattern: str, index: int, groups: list[bool]) -> tuple[int, bool]:
    """Read one token that is not a quantifier, tracking the open groups.

    Args:
        pattern: A pattern the portable dialect has already accepted.
        index: Where the token starts.
        groups: For each open group, whether it holds a quantifier or ``|``; updated in place.

    Returns:
        The index after the token, and whether it closed a group holding a quantifier or ``|``.
    """
    char = pattern[index]
    if char == ")":
        closed = groups.pop()
        if closed and groups:
            groups[-1] = True
        return index + 1, closed
    if char == "\\":
        return index + 2, False
    if char == "[":
        return _class_end(pattern, index), False
    if char == "(":
        groups.append(False)
        return index + (3 if pattern.startswith("(?", index) else 1), False
    if char == "|" and groups:
        groups[-1] = True
    return index + 1, False


def _repeats_nothing_complex(pattern: str) -> bool:
    """Report whether no repeating quantifier applies to a group holding a quantifier or ``|``.

    Args:
        pattern: A pattern the portable dialect has already accepted.

    Returns:
        Whether the pattern is free of nested repetition.
    """
    groups: list[bool] = []
    complex_atom = False
    index = 0
    while index < len(pattern):
        char = pattern[index]
        if char not in _QUANTIFIER_STARTS:
            index, complex_atom = _atom_end(pattern, index, groups)
            continue
        high, index = _quantifier_end(pattern, index)
        if complex_atom and (high is None or high > 1):
            return False
        if groups:
            groups[-1] = True
        complex_atom = False
    return True


def is_bounded_pattern(pattern: str) -> bool:
    """Check a ``matches`` pattern against the portable dialect and the backtracking limits.

    Args:
        pattern: The pattern as written in the flag.

    Returns:
        Whether the pattern is portable, at most ``MAX_PATTERN_LENGTH`` code points long and free
        of a repeating quantifier on a group that holds a quantifier or an alternation.
    """
    return (
        len(pattern) <= MAX_PATTERN_LENGTH
        and portable_source(pattern) is not None
        and _repeats_nothing_complex(pattern)
    )


def _search(compiled: regex.Pattern[str], attribute: str, code: ErrorCode) -> bool:
    """Search an attribute within what is left of the evaluation's budget.

    Args:
        compiled: The compiled pattern.
        attribute: The attribute value.
        code: The error code when the budget runs out.

    Returns:
        Whether the pattern is found in the attribute.

    Raises:
        EvaluationError: The budget ran out before or during the search.
    """
    deadline = _deadline.get()
    remaining = MATCH_BUDGET_SECONDS if deadline is None else deadline - time.monotonic()
    if remaining <= 0:
        raise EvaluationError(code)
    try:
        return compiled.search(attribute, timeout=remaining) is not None
    except TimeoutError as error:
        raise EvaluationError(code) from error


def _bounded_matches(values: Sequence[object], code: ErrorCode) -> Predicate:
    """Build a ``matches`` predicate whose searches run under the evaluation's budget.

    Args:
        values: The clause values, already accepted by the engine's own builder.
        code: The error code for malformed values or an overrun budget.

    Returns:
        A predicate true when a string attribute contains a match for any pattern.

    Raises:
        EvaluationError: A pattern breaks the backtracking limits.
    """
    compiled: list[regex.Pattern[str]] = []
    for value in values:
        source = portable_source(value) if isinstance(value, str) else None
        if not isinstance(value, str) or source is None or not is_bounded_pattern(value):
            raise EvaluationError(code)
        compiled.append(regex.compile(source, _FLAGS))
    return lambda attribute: (
        isinstance(attribute, str) and any(_search(pattern, attribute, code) for pattern in compiled)
    )


def bounded_build_predicate(op: str, values: Sequence[object], code: ErrorCode) -> Predicate:
    """Build an attribute predicate as the engine does, bounding ``matches`` searches.

    Args:
        op: The operator.
        values: The clause values.
        code: The error code when the operator or values are malformed.

    Returns:
        The engine's predicate, or for ``matches`` a bounded one with the same meaning.

    Raises:
        EvaluationError: The operator or values are malformed.
    """
    predicate = build_predicate(op, values, code)
    if op != "matches":
        return predicate
    return _bounded_matches(values, code)


def install_bounded_matches() -> None:
    """Make the engine build every attribute predicate with `bounded_build_predicate`."""
    model.__dict__["build_predicate"] = bounded_build_predicate


@contextmanager
def match_budget(seconds: float = MATCH_BUDGET_SECONDS) -> Iterator[None]:
    """Share one time budget among all ``matches`` searches inside the block.

    Args:
        seconds: The budget.

    Yields:
        Nothing; the budget applies until the block exits.
    """
    token = _deadline.set(time.monotonic() + seconds)
    try:
        yield
    finally:
        _deadline.reset(token)
