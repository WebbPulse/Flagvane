"""The API's bounded ``matches`` evaluation, save-time pattern limits and context string cap."""

import json
import time
from pathlib import Path
from typing import Final

import pytest
from flagvane.evaluation import evaluate
from flagvane.evaluation.result import EvaluationError
from pydantic import JsonValue, ValidationError

from app.matching import bounded_build_predicate, install_bounded_matches, match_budget
from app.models import MAX_CONTEXT_STRING_BYTES, Clause, EvaluationRequest
from app.portable_regex import MAX_PATTERN_LENGTH

ROOT: Final = Path(__file__).resolve().parents[2]
SDK_RULE: Final = ROOT / "sdks" / "python" / "src" / "flagvane" / "evaluation" / "regex.py"
API_RULE: Final = ROOT / "backend" / "app" / "portable_regex.py"
SHARED_PATTERNS: Final = json.loads((ROOT / "spec" / "conformance" / "matches.json").read_text())["patterns"]

CATASTROPHIC: Final = ["^(a+)+$", "(a|a)*$", "(a*)*$", "(a{1000}){1000}", "(?:a|b)+", "((a+)?)*", "(a?){2,3}"]
BOUNDED: Final = [
    ".*foo.*",
    "^.*foo.*$",
    "^.*@.*$",
    r"^[^@]+@[^@]+\.[^@]+$",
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


def _save(pattern: JsonValue) -> Clause:
    """Validate a ``matches`` clause as saving a flag does.

    Args:
        pattern: The clause's only operand.

    Returns:
        The validated clause.
    """
    return Clause.model_validate({"attribute": "attr", "op": "matches", "values": [pattern]})


def test_the_api_and_the_python_sdk_hold_the_same_rule() -> None:
    """The API's copy of the pattern rule is byte for byte the Python SDK's."""
    assert API_RULE.read_bytes() == SDK_RULE.read_bytes(), f"copy {SDK_RULE} over {API_RULE}"


@pytest.mark.parametrize("entry", SHARED_PATTERNS)
def test_a_pattern_saves_exactly_when_the_sdks_run_it(entry: dict[str, str]) -> None:
    """Saving accepts and refuses each shared conformance pattern as every SDK does.

    Args:
        entry: A pattern with the outcome all SDKs share.
    """
    if entry["outcome"] == "refused":
        with pytest.raises(ValidationError):
            _save(entry["pattern"])
    else:
        assert _save(entry["pattern"]).values == [entry["pattern"]]


@pytest.mark.parametrize("pattern", BOUNDED)
def test_an_ordinary_pattern_saves_as_written(pattern: str) -> None:
    """A pattern the SDKs run is stored unchanged.

    Args:
        pattern: A supported pattern.
    """
    assert _save(pattern).values == [pattern]


@pytest.mark.parametrize(
    "pattern", [*CATASTROPHIC, "x" * (MAX_PATTERN_LENGTH + 1), "(?i)a", "(", r"a\s", "foo.*bar.*baz", 7]
)
def test_an_unsupported_pattern_is_refused_at_save_with_what_to_write(pattern: JsonValue) -> None:
    """Saving a pattern the SDKs refuse fails, naming the operand and the supported alternatives.

    Args:
        pattern: An operand the SDKs refuse.
    """
    with pytest.raises(ValidationError, match=r"values\.0: this matches pattern .* a\+ instead of \(a\+\)\+"):
        _save(pattern)


@pytest.mark.parametrize("pattern", ["^foo.*bar.*baz", "[ab]*", "a+", r"a[ \t\n]"])
def test_the_suggested_rewrites_save(pattern: str) -> None:
    """Every rewrite the refusal suggests is itself accepted.

    Args:
        pattern: A suggested rewrite.
    """
    assert _save(pattern).values == [pattern]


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
    ("pattern", "reason", "code"),
    [
        ("a*a*a*$", "TARGETING_MATCH", None),
        ("a*a*a*(?=b)", "DEFAULT", None),
        ("ba*a*a*c", "ERROR", "MALFORMED_FLAG"),
        (r"x\w*\w*\w*[^\w!]", "ERROR", "MALFORMED_FLAG"),
    ],
)
def test_adjacent_quantifiers_on_a_long_input_answer_as_the_sdks_do(
    pattern: str, reason: str, code: str | None
) -> None:
    """Adjacent quantifiers against a 1 KiB adversarial input answer, or are refused, in under 100 ms.

    Args:
        pattern: A pattern with adjacent quantifiers that Python ``re`` backtracks on for seconds.
        reason: The expected reason.
        code: The expected error code.
    """
    started = time.perf_counter()
    with match_budget():
        result = evaluate(_flag(pattern), _context("a" * (MAX_CONTEXT_STRING_BYTES - 1) + "!"), {}, {})

    assert time.perf_counter() - started < 0.1
    assert (result.reason, result.error_code) == (reason, code)


def _spend_cpu(seconds: float) -> None:
    """Keep the calling thread busy.

    Args:
        seconds: How much CPU time to use.
    """
    end = time.thread_time() + seconds
    while time.thread_time() < end:
        pass


SLOW_PATTERN: Final = "(?:.+a|.+a|.+a)(?=b)"
"""A supported pattern that takes tens of milliseconds to search 1 KiB for."""


def _slow_flag(key: str, prerequisites: list[str]) -> dict[str, JsonValue]:
    """Build a flag with twenty slow rules, none of which matches.

    Args:
        key: The flag's key.
        prerequisites: The keys of the flags it requires.

    Returns:
        The flag config.
    """
    rules: list[JsonValue] = [
        {
            "id": f"rule-{index}",
            "clauses": [{"attribute": "attr", "op": "matches", "values": [SLOW_PATTERN]}],
            "variation": 1,
        }
        for index in range(20)
    ]
    required: list[JsonValue] = [{"key": required_key, "variation": 0} for required_key in prerequisites]
    return {**_flag(SLOW_PATTERN), "key": key, "rules": rules, "prerequisites": required}


def test_the_budget_caps_all_slow_rules_and_prerequisites_of_one_evaluation() -> None:
    """Slow rules spread over a flag and its prerequisites share one budget and end in the documented error."""
    names = [f"required-{index}" for index in range(10)]
    flags = {name: _slow_flag(name, []) for name in names}
    started = time.thread_time()
    with match_budget(0.2):
        result = evaluate(_slow_flag("flag", names), _context("a" * MAX_CONTEXT_STRING_BYTES), {}, flags)

    assert (result.reason, result.error_code) == ("ERROR", "MALFORMED_FLAG")
    assert 0.2 <= time.thread_time() - started < 0.4


def test_compiling_patterns_spends_the_budget() -> None:
    """A spent budget stops a ``matches`` clause from compiling, even if no attribute would be searched."""
    with match_budget(0.02):
        _spend_cpu(0.03)
        with pytest.raises(EvaluationError):
            bounded_build_predicate("matches", ["^user-[0-9]+$"], "MALFORMED_FLAG")


def test_a_stalled_process_does_not_spend_the_budget() -> None:
    """A pause longer than the budget leaves a harmless search its full time."""
    predicate = bounded_build_predicate("matches", ["^user-[0-9]+$"], "MALFORMED_FLAG")
    with match_budget(0.02):
        time.sleep(0.06)
        assert predicate("user-42")


def test_the_budget_is_shared_by_every_search_in_an_evaluation() -> None:
    """Once the budget is spent, the next search fails at once instead of starting a new one."""
    predicate = bounded_build_predicate("matches", ["^user-[0-9]+$"], "MALFORMED_FLAG")
    with match_budget(0.02):
        assert predicate("user-42")
        _spend_cpu(0.03)
        with pytest.raises(EvaluationError):
            predicate("user-42")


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
