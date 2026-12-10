"""Tests that stored flags render to the snapshot schema and evaluate like the conformance fixtures."""

import json
from typing import Any

import pytest
from flagvane.evaluation import evaluate
from jsonschema import Draft202012Validator

from app.snapshot import flag_config
from tests.conformance import CASES, SPEC, RefusedError, stored

SCHEMA = json.loads((SPEC / "snapshot" / "schema.json").read_text(encoding="utf-8"))
VALIDATOR = Draft202012Validator(SCHEMA)
MINIMUM_CASES = 100

type Json = dict[str, Any]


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
        flag, configuration = stored(raw)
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
