"""The API's bounded ``matches`` evaluation, save-time pattern limits and context string cap."""

import time
from typing import Final

import pytest
from flagvane.evaluation import evaluate
from flagvane.evaluation.result import EvaluationError
from pydantic import JsonValue, ValidationError

from app.matching import (
    MAX_PATTERN_LENGTH,
    bounded_build_predicate,
    install_bounded_matches,
    is_bounded_pattern,
    match_budget,
)
from app.models import MAX_CONTEXT_STRING_BYTES, Clause, EvaluationRequest

CATASTROPHIC: Final = ["^(a+)+$", "(a|a)*$", "(a*)*$", "(a{1000}){1000}", "(?:a|b)+", "((a+)?)*", "(a?){2,3}"]
BOUNDED: Final = [
    "^user-[0-9]+$",
    "(a+)?",
    "(a|b)?",
    "(ab){3}",
    "(?:ab)+",
    r"(\()+",
    r"[\]a]+",
    "[(|]+",
    "a{2,3}?",
    "(?=a+)a",
    "x" * MAX_PATTERN_LENGTH,
]

UNHURRIED_SECONDS: Final = 60.0
"""A budget no harmless search can spend, so a pause on a busy runner cannot turn a match into an error."""


def _flag(pattern: str) -> dict[str, JsonValue]:
    """Build a flag config with one ``matches`` rule.

    Args:
        pattern: The rule's pattern.

    Returns:
        The flag config.
    """
    return {
        "key": "flag",
        "on": True,
        "salt": "salt",
        "variations": ["fallthrough", "matched", "off"],
        "off_variation": 2,
        "fallthrough": {"variation": 0},
        "rules": [
            {
                "id": "rule-1",
                "clauses": [{"attribute": "attr", "op": "matches", "values": [pattern]}],
                "variation": 1,
            }
        ],
    }


def _context(attr: str) -> dict[str, JsonValue]:
    """Build a context carrying one attribute.

    Args:
        attr: The attribute value.

    Returns:
        The context.
    """
    return {"kind": "user", "targetingKey": "user-1", "attributes": {"attr": attr}}


@pytest.fixture(autouse=True)
def _bounded() -> None:
    """Make the engine build bounded ``matches`` predicates, as the API does at import."""
    install_bounded_matches()


@pytest.mark.parametrize("pattern", CATASTROPHIC)
def test_nested_repetition_is_not_bounded(pattern: str) -> None:
    """A repeating quantifier on a group holding a quantifier or an alternation is refused.

    Args:
        pattern: A pattern that backtracks exponentially.
    """
    assert not is_bounded_pattern(pattern)


@pytest.mark.parametrize("pattern", BOUNDED)
def test_patterns_without_nested_repetition_are_bounded(pattern: str) -> None:
    """A portable pattern with no nested repetition is accepted.

    Args:
        pattern: A portable pattern.
    """
    assert is_bounded_pattern(pattern)


@pytest.mark.parametrize("pattern", ["x" * (MAX_PATTERN_LENGTH + 1), "(?i)a", "("])
def test_long_or_non_portable_patterns_are_not_bounded(pattern: str) -> None:
    """A pattern over the length cap or outside the portable dialect is refused.

    Args:
        pattern: The pattern.
    """
    assert not is_bounded_pattern(pattern)


@pytest.mark.parametrize("pattern", CATASTROPHIC)
def test_a_clause_with_nested_repetition_is_refused_at_save(pattern: str) -> None:
    """Saving a ``matches`` clause with nested repetition fails validation.

    Args:
        pattern: A pattern that backtracks exponentially.
    """
    with pytest.raises(ValidationError):
        Clause.model_validate({"attribute": "attr", "op": "matches", "values": [pattern]})


@pytest.mark.parametrize("pattern", CATASTROPHIC)
def test_a_stored_flag_with_nested_repetition_evaluates_as_malformed(pattern: str) -> None:
    """A flag stored before the limits evaluates as ``MALFORMED_FLAG`` instead of backtracking.

    Args:
        pattern: A pattern that backtracks exponentially.
    """
    started = time.perf_counter()
    result = evaluate(_flag(pattern), _context("a" * 35 + "b"), {}, {})

    assert (result.reason, result.error_code) == ("ERROR", "MALFORMED_FLAG")
    assert time.perf_counter() - started < 0.1


@pytest.mark.parametrize(
    ("pattern", "reason"),
    [("a*a*a*$", "TARGETING_MATCH"), ("a*a*a*(?=b)", "ERROR"), (r"\w*\w*\w*[^\w!]", "ERROR")],
)
def test_polynomial_backtracking_on_a_long_input_finishes_under_100_ms(pattern: str, reason: str) -> None:
    """Adjacent quantifiers against a 1 KiB adversarial input answer, or stop at the budget, in under 100 ms.

    Args:
        pattern: A pattern with adjacent quantifiers that Python ``re`` backtracks on for seconds.
        reason: The expected reason: the real answer, or ``ERROR`` when the search overruns the budget.
    """
    started = time.perf_counter()
    with match_budget():
        result = evaluate(_flag(pattern), _context("a" * (MAX_CONTEXT_STRING_BYTES - 1) + "!"), {}, {})

    assert time.perf_counter() - started < 0.1
    assert result.reason == reason
    assert result.error_code == (None if reason != "ERROR" else "MALFORMED_FLAG")


def test_the_budget_is_shared_by_every_search_in_an_evaluation() -> None:
    """Once one search spends the budget, the next fails at once instead of starting a new one."""
    predicate = bounded_build_predicate("matches", ["a*a*a*(?=b)"], "MALFORMED_FLAG")
    hostile = "a" * (MAX_CONTEXT_STRING_BYTES - 1) + "!"
    started = time.perf_counter()
    with match_budget():
        for _ in range(5):
            with pytest.raises(EvaluationError):
                predicate(hostile)

    assert time.perf_counter() - started < 0.1


@pytest.mark.parametrize(
    ("pattern", "attr", "matched"),
    [
        ("^a{2,3}$", "aaa", True),
        ("^(a+)?b$", "aab", True),
        ("^user-[0-9]+$", "user-42\n", False),
        ("caf\\b", "café", True),
    ],
)
def test_bounded_matches_keeps_the_engine_semantics(pattern: str, attr: str, *, matched: bool) -> None:
    """The bounded search reads portable patterns exactly as the engine's ``re`` search does.

    Args:
        pattern: The pattern.
        attr: The attribute value.
        matched: Whether the rule should match.
    """
    with match_budget(UNHURRIED_SECONDS):
        result = evaluate(_flag(pattern), _context(attr), {}, {})

    assert result.reason == ("TARGETING_MATCH" if matched else "DEFAULT")


@pytest.mark.parametrize(
    "context",
    [
        {"targetingKey": "a" * 10_000},
        {"attributes": {"email": "a" * (MAX_CONTEXT_STRING_BYTES + 1)}},
        {"attributes": {"tags": ["ok", "é" * (MAX_CONTEXT_STRING_BYTES // 2 + 1)]}},
        {"attributes": {"a" * (MAX_CONTEXT_STRING_BYTES + 1): True}},
    ],
)
def test_an_oversized_context_string_is_refused(context: dict[str, JsonValue]) -> None:
    """Any string over the cap, key or value, at any depth, fails request validation.

    Args:
        context: The evaluation context.
    """
    with pytest.raises(ValidationError):
        EvaluationRequest.model_validate({"flag_key": "flag", "context": context})


def test_a_context_string_at_the_cap_is_accepted() -> None:
    """A string of exactly ``MAX_CONTEXT_STRING_BYTES`` bytes is accepted."""
    request = EvaluationRequest.model_validate(
        {"flag_key": "flag", "context": {"targetingKey": "a" * MAX_CONTEXT_STRING_BYTES}}
    )

    assert request.context["targetingKey"] == "a" * MAX_CONTEXT_STRING_BYTES
