"""Run the engine against every shared conformance fixture in ``spec/conformance``."""

from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path
from typing import TYPE_CHECKING, Final, Literal, TypedDict

import pytest

from flagvane.evaluation import bucket, evaluate
from flagvane.evaluation.hashing import value_digest

if TYPE_CHECKING:
    from flagvane.evaluation import JSONValue

FIXTURES: Final = Path(__file__).resolve().parents[3] / "spec" / "conformance"
SCHEMA_FILE: Final = "schema.json"
RESULT_DEFAULTS: Final[dict[str, JSONValue]] = {
    "rule_id": None,
    "error_code": None,
    "prerequisite_key": None,
    "error_message": None,
}


class _CaseRequired(TypedDict):
    """Required keys of an evaluation case."""

    name: str
    flag: JSONValue
    context: JSONValue
    expected: dict[str, JSONValue]


class Case(_CaseRequired, total=False):
    """One evaluation case."""

    segments: JSONValue
    flags: JSONValue
    hash_salt: str


class BucketCase(TypedDict):
    """One bucketing golden value."""

    flag_key: str
    salt: str
    bucket_by_value: str
    bucket: int


class DigestCase(TypedDict):
    """One client snapshot value digest golden value."""

    salt: str
    value: str | float | bool
    digest: str


class PatternCase(TypedDict):
    """One ``matches`` pattern and what every engine does with it."""

    pattern: str
    subject: str
    outcome: Literal["refused", "found", "absent"]


class FixtureFile(TypedDict, total=False):
    """A fixture file: evaluation cases, bucketing golden values or ``matches`` pattern outcomes."""

    description: str
    cases: list[Case]
    buckets: list[BucketCase]
    digests: list[DigestCase]
    patterns: list[PatternCase]


def _load() -> dict[str, FixtureFile]:
    """Load every fixture file.

    Returns:
        The parsed fixture files keyed by file stem.
    """
    loaded: dict[str, FixtureFile] = {}
    for path in sorted(FIXTURES.glob("*.json")):
        if path.name != SCHEMA_FILE:
            loaded[path.stem] = json.loads(path.read_text(encoding="utf-8"))
    return loaded


FILES: Final = _load()
CASES: Final = [
    pytest.param(case, id=f"{stem}: {case['name']}") for stem, data in FILES.items() for case in data.get("cases", [])
]
BUCKETS: Final = [
    pytest.param(entry, id=f"{entry['flag_key']}.{entry['salt']}.{entry['bucket_by_value']}")
    for data in FILES.values()
    for entry in data.get("buckets", [])
]

DIGESTS: Final = [
    pytest.param(entry, id=f"{entry['salt']}.{entry['value']!r}")
    for data in FILES.values()
    for entry in data.get("digests", [])
]

PATTERNS: Final = [
    pytest.param(entry, id=f"{entry['pattern']} {entry['outcome']}")
    for data in FILES.values()
    for entry in data.get("patterns", [])
]
PATTERN_RESULTS: Final[dict[str, tuple[JSONValue, str, str | None]]] = {
    "refused": (None, "ERROR", "MALFORMED_FLAG"),
    "found": (True, "TARGETING_MATCH", None),
    "absent": (False, "DEFAULT", None),
}


def _canonical(value: object) -> str:
    """Serialize a value so that booleans and numbers never compare equal.

    Args:
        value: A JSON-compatible value.

    Returns:
        Sorted-key JSON text.
    """
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


def test_fixtures_are_present() -> None:
    """Every fixture file holds cases or golden values, and case names are unique per file."""
    assert FILES
    for stem, data in FILES.items():
        names = [case["name"] for case in data.get("cases", [])]
        assert names or data.get("buckets") or data.get("patterns"), stem
        assert len(names) == len(set(names)), stem
    assert len(BUCKETS) >= 50


@pytest.mark.parametrize("case", CASES)
def test_engine_conforms(case: Case) -> None:
    """The engine's full result equals the fixture's expected result."""
    result = evaluate(
        case["flag"],  # pyright: ignore[reportArgumentType]
        case["context"],  # pyright: ignore[reportArgumentType]
        case.get("segments", {}),  # pyright: ignore[reportArgumentType]
        case.get("flags", {}),  # pyright: ignore[reportArgumentType]
        case.get("hash_salt"),
    )
    actual = {**asdict(result), "error_message": None}
    assert _canonical(actual) == _canonical({**RESULT_DEFAULTS, **case["expected"]})


@pytest.mark.parametrize("entry", BUCKETS)
def test_bucketing_matches_golden_values(entry: BucketCase) -> None:
    """The engine's bucket equals the independently computed golden bucket."""
    assert bucket(entry["flag_key"], entry["salt"], entry["bucket_by_value"]) == entry["bucket"]


def test_digest_golden_values_are_present() -> None:
    """The shared fixtures pin client snapshot digests."""
    assert DIGESTS


@pytest.mark.parametrize("entry", DIGESTS)
def test_value_digests_match_golden_values(entry: DigestCase) -> None:
    """The engine digests a value exactly as the service does when it renders a client snapshot."""
    assert value_digest(entry["salt"], entry["value"]) == entry["digest"]


def test_pattern_outcomes_are_present() -> None:
    """The shared fixtures pin both refused and working ``matches`` patterns."""
    outcomes = {entry["outcome"] for data in FILES.values() for entry in data.get("patterns", [])}
    assert outcomes == set(PATTERN_RESULTS)


@pytest.mark.parametrize("entry", PATTERNS)
def test_matches_patterns_have_the_shared_outcome(entry: PatternCase) -> None:
    """The engine refuses, finds or misses a pattern exactly as the fixture says."""
    result = evaluate(
        {
            "key": "flag",
            "on": True,
            "salt": "salt",
            "variations": [False, True],
            "off_variation": 0,
            "fallthrough": {"variation": 0},
            "rules": [
                {
                    "id": "rule",
                    "clauses": [{"attribute": "attr", "op": "matches", "values": [entry["pattern"]]}],
                    "variation": 1,
                }
            ],
        },
        {"kind": "user", "targetingKey": "user-1", "attributes": {"attr": entry["subject"]}},
        {},
        {},
    )
    assert (result.value, result.reason, result.error_code) == PATTERN_RESULTS[entry["outcome"]]
    assert (result.error_message is not None) is (entry["outcome"] == "refused")
    if result.error_message is not None:
        assert _canonical(entry["pattern"]) in result.error_message
