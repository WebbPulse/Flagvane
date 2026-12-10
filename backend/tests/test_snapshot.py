"""Tests that stored flags render to the snapshot schema and evaluate like the conformance fixtures."""

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from flagvane.evaluation import evaluate
from jsonschema import Draft202012Validator
from pydantic import ValidationError

from app.models import Flag, FlagDefaults, FlagEnvironment, Targeting, Variation
from app.snapshot import flag_config

SPEC = Path(__file__).resolve().parents[2] / "spec"
SCHEMA = json.loads((SPEC / "snapshot" / "schema.json").read_text(encoding="utf-8"))
VALIDATOR = Draft202012Validator(SCHEMA)
MOMENT = datetime(2026, 1, 1, tzinfo=UTC)
MINIMUM_CASES = 100
TARGETING_FIELDS = ("off_variation", "fallthrough", "targets", "rules", "prerequisites")

type Json = dict[str, Any]


def _cases() -> list[tuple[str, Json]]:
    """Every conformance case that evaluates a flag.

    Returns:
        Each case's id and body.
    """
    cases: list[tuple[str, Json]] = []
    for path in sorted((SPEC / "conformance").glob("*.json")):
        if path.name == "schema.json":
            continue
        document = json.loads(path.read_text(encoding="utf-8"))
        cases.extend((f"{path.stem}: {case['name']}", case) for case in document.get("cases", []))
    return cases


CASES = _cases()


class RefusedError(Exception):
    """The API would refuse a conformance flag."""


def _stored(raw: object) -> tuple[Flag, FlagEnvironment]:
    """Build the stored flag and configuration a conformance flag corresponds to.

    Args:
        raw: The conformance flag config.

    Returns:
        The flag definition and its environment configuration.

    Raises:
        RefusedError: When the API would refuse the flag, as malformed or inconsistent.
    """
    if not isinstance(raw, dict):
        raise RefusedError
    try:
        flag, configuration = _validated(raw)
    except ValidationError as exc:
        raise RefusedError from exc
    if configuration.targeting.index_problems(len(flag.variations)):
        raise RefusedError
    return flag, configuration


def _validated(raw: Json) -> tuple[Flag, FlagEnvironment]:
    """Validate a conformance flag through the API's models.

    Args:
        raw: The conformance flag config.

    Returns:
        The flag definition and its environment configuration.
    """
    variations = raw.get("variations")
    flag = Flag.model_validate(
        {
            "key": raw.get("key"),
            "name": "Flag",
            "description": "",
            "version": 1,
            "archived": False,
            "created_at": MOMENT,
            "updated_at": MOMENT,
            "project_key": "project",
            "kind": "json",
            "variations": [Variation(value=value) for value in variations]
            if isinstance(variations, list)
            else variations,
            "defaults": FlagDefaults(on_variation=0, off_variation=0),
            "client_side": False,
            "tags": [],
            "salt": raw.get("salt"),
        },
        strict=True,
    )
    targeting = Targeting.model_validate({field: raw[field] for field in TARGETING_FIELDS if field in raw})
    configuration = FlagEnvironment.model_validate(
        {
            "project_key": "project",
            "environment_key": "production",
            "flag_key": flag.key,
            "on": raw.get("on"),
            "targeting": targeting,
            "version": raw.get("version", 1),
            "updated_at": MOMENT,
        },
        strict=True,
    )
    return flag, configuration


def _outcome(result: object) -> tuple[object, ...]:
    """The comparable fields of an evaluation result.

    Args:
        result: The evaluation result.

    Returns:
        Its value, variation index, reason, rule id, error code and prerequisite key.
    """
    return tuple(
        getattr(result, name)
        for name in ("value", "variation_index", "reason", "rule_id", "error_code", "prerequisite_key")
    )


@pytest.mark.parametrize(("name", "case"), CASES, ids=[name for name, _ in CASES])
def test_stored_flags_evaluate_like_the_fixtures(name: str, case: Json) -> None:
    """A fixture flag the API accepts renders to a schema-valid config that evaluates identically.

    A fixture flag the API refuses must be one the engine also refuses, with an ``ERROR``.
    """
    del name
    raw: object = case["flag"]
    if isinstance(raw, dict) and raw.get("salt") == "":
        pytest.skip("The service generates every salt, never an empty one, and the schema requires one.")
    segments: Json = case.get("segments", {})
    flags: Json = case.get("flags", {})
    try:
        flag, configuration = _stored(raw)
    except RefusedError:
        assert case["expected"]["reason"] == "ERROR"
        return

    rendered = flag_config(flag, configuration)

    VALIDATOR.validate(
        {
            "schema_version": 1,
            "version": 1,
            "project": "project",
            "environment": "production",
            "flags": {rendered["key"]: rendered},
            "segments": {},
        }
    )
    expected = evaluate(case["flag"], case["context"], segments, flags)
    actual = evaluate(rendered, case["context"], segments, flags)
    assert _outcome(actual) == _outcome(expected)


def test_the_fixtures_were_found() -> None:
    """The conformance suite is present, so the parametrized test is not vacuous."""
    assert len(CASES) > MINIMUM_CASES
