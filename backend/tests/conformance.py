"""The shared conformance fixtures, and the stored flags the API would hold for them."""

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from app.models import Flag, FlagDefaults, FlagEnvironment, Targeting, Variation

SPEC = Path(__file__).resolve().parents[2] / "spec"
MOMENT = datetime(2026, 1, 1, tzinfo=UTC)
TARGETING_FIELDS = ("off_variation", "fallthrough", "targets", "rules", "prerequisites")

type Json = dict[str, Any]


def _cases() -> list[tuple[str, Json]]:
    """Every conformance case that evaluates a flag as the API stores it, so not the client-only hashed form.

    Returns:
        Each case's id and body.
    """
    cases: list[tuple[str, Json]] = []
    for path in sorted((SPEC / "conformance").glob("*.json")):
        if path.name == "schema.json":
            continue
        document = json.loads(path.read_text(encoding="utf-8"))
        cases.extend(
            (f"{path.stem}: {case['name']}", case) for case in document.get("cases", []) if "hash_salt" not in case
        )
    return cases


CASES = _cases()
"""Every conformance case that evaluates a flag, with its id."""


class RefusedError(Exception):
    """The API would refuse a conformance flag."""


def stored(raw: object) -> tuple[Flag, FlagEnvironment]:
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
