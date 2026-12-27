"""Bounded ``matches`` evaluation for the API's copy of the SDK engine.

The API runs the published ``flagvane`` engine, whose ``matches`` operator searches with Python
``re``. A backtracking search can take exponential time on a nested quantifier such as ``(a+)+``
and polynomial time on adjacent ones such as ``a*a*a*$``, and either pins the shared API Lambda.
This module swaps the engine's predicate builder for one that, for ``matches`` only, refuses every
pattern the SDKs refuse, by the rule in `app.portable_regex`, and searches with the ``regex``
package under one CPU time budget per evaluation. The rule bounds each search; the budget bounds
their total, since one flag may hold thousands of patterns. It counts CPU time, so a
stalled process does not spend it. A clause whose search overruns the budget fails with the clause's
malformed code, so the evaluation answers ``ERROR`` with ``MALFORMED_FLAG`` instead of hanging. Every
other operator is still the engine's own.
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
from flagvane.evaluation.result import EvaluationError

from app.portable_regex import portable_source

MATCH_BUDGET_SECONDS: Final = 1.0
"""The most CPU time all ``matches`` searches of one evaluation may take together."""

_FLAGS: Final = regex.ASCII | regex.DOTALL

_deadline: ContextVar[float | None] = ContextVar("matches_deadline", default=None)

Predicate = Callable[[object], bool]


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
    remaining = MATCH_BUDGET_SECONDS if deadline is None else deadline - time.thread_time()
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
        EvaluationError: A pattern is one the SDKs refuse.
    """
    compiled: list[regex.Pattern[str]] = []
    for value in values:
        source = portable_source(value) if isinstance(value, str) else None
        if source is None:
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
    """Share one CPU time budget among all ``matches`` searches inside the block.

    Args:
        seconds: The budget, in CPU seconds of the calling thread.

    Yields:
        Nothing; the budget applies until the block exits.
    """
    token = _deadline.set(time.thread_time() + seconds)
    try:
        yield
    finally:
        _deadline.reset(token)
