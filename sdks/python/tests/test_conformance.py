"""Run the engine against every shared conformance fixture in ``spec/conformance``."""

from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path
from typing import TYPE_CHECKING, Final, TypedDict

import pytest

from flagvane.evaluation import bucket, evaluate

if TYPE_CHECKING:
    from flagvane.evaluation import JSONValue

FIXTURES: Final = Path(__file__).resolve().parents[3] / "spec" / "conformance"
SCHEMA_FILE: Final = "schema.json"
RESULT_DEFAULTS: Final[dict[str, JSONValue]] = {"rule_id": None, "error_code": None, "prerequisite_key": None}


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


class BucketCase(TypedDict):
    """One bucketing golden value."""

    flag_key: str
    salt: str
    bucket_by_value: str
    bucket: int


class FixtureFile(TypedDict, total=False):
    """A fixture file: either evaluation cases or bucketing golden values."""

    description: str
    cases: list[Case]
    buckets: list[BucketCase]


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
        assert names or data.get("buckets"), stem
        assert len(names) == len(set(names)), stem
    assert len(BUCKETS) >= 50  # noqa: PLR2004


@pytest.mark.parametrize("case", CASES)
def test_engine_conforms(case: Case) -> None:
    """The engine's full result equals the fixture's expected result."""
    result = evaluate(
        case["flag"],  # pyright: ignore[reportArgumentType]
        case["context"],  # pyright: ignore[reportArgumentType]
        case.get("segments", {}),  # pyright: ignore[reportArgumentType]
        case.get("flags", {}),  # pyright: ignore[reportArgumentType]
    )
    assert _canonical(asdict(result)) == _canonical({**RESULT_DEFAULTS, **case["expected"]})


@pytest.mark.parametrize("entry", BUCKETS)
def test_bucketing_matches_golden_values(entry: BucketCase) -> None:
    """The engine's bucket equals the independently computed golden bucket."""
    assert bucket(entry["flag_key"], entry["salt"], entry["bucket_by_value"]) == entry["bucket"]
