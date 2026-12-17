"""The validated inputs every CLI command and MCP tool takes, mirroring the API's own limits.

Each is an annotated type, so the MCP server publishes its constraints in the tool's input
schema and refuses a bad argument before any request, and the CLI checks the same rules
through `validate`.
"""

import math
from typing import Annotated, Final, Literal

from pydantic import AfterValidator, Field, JsonValue, StringConstraints, TypeAdapter, ValidationError

from flagvane_cli.errors import FlagvaneError

KEY_PATTERN: Final = r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$"
"""A project, environment, flag or tag key, as the API accepts it."""

ROLLOUT_TOTAL: Final = 100_000
"""The sum of a rollout's weights: one weight unit is a thousandth of a percent."""

UNITS_PER_PERCENT: Final = ROLLOUT_TOTAL // 100
"""Rollout weight units in one percent."""

MAX_VARIATIONS: Final = 100
"""The most variations a flag may have."""

MAX_TAGS: Final = 50
"""The most tags a flag may carry."""

MAX_CONTEXT_ATTRIBUTES: Final = 200
"""The most top-level attributes an evaluation context may have."""

MAX_PAGE_SIZE: Final = 100
"""The largest page a list route returns."""


def _thousandths(value: float) -> float:
    """Refuse a percentage finer than the rollout's resolution.

    Args:
        value: The percentage.

    Returns:
        The percentage, unchanged.

    Raises:
        ValueError: When it has more than three decimal places.
    """
    units = value * UNITS_PER_PERCENT
    if not math.isclose(units, round(units), abs_tol=1e-6):
        msg = "A rollout percentage has at most three decimal places."
        raise ValueError(msg)
    return value


Key = Annotated[str, StringConstraints(pattern=KEY_PATTERN)]
"""A project, environment or flag key."""

OrgRef = Annotated[str, StringConstraints(min_length=1, max_length=128)]
"""An org's id or slug."""

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
"""A display name."""

Description = Annotated[str, StringConstraints(max_length=2000)]
"""A description."""

Tags = Annotated[list[Annotated[str, StringConstraints(pattern=KEY_PATTERN)]], Field(max_length=MAX_TAGS)]
"""A flag's tags."""

FlagKind = Literal["boolean", "string", "number", "json"]
"""The type of value a flag serves."""

VariationIndex = Annotated[int, Field(ge=0, lt=MAX_VARIATIONS)]
"""A position in a flag's variations."""

Percentage = Annotated[float, Field(ge=0, le=100, allow_inf_nan=False), AfterValidator(_thousandths)]
"""A rollout percentage, 0 to 100 in steps of a thousandth."""

Context = Annotated[dict[str, JsonValue], Field(max_length=MAX_CONTEXT_ATTRIBUTES)]
"""An evaluation context, shaped like the SDKs' ``EvaluationContext``, such as ``{"targetingKey": "user-1"}``."""

Limit = Annotated[int, Field(ge=1, le=MAX_PAGE_SIZE)]
"""A list page size."""

Cursor = Annotated[str, StringConstraints(min_length=1, max_length=2048)]
"""The cursor a previous list page returned."""


def validate[T](kind: TypeAdapter[T], value: object, what: str) -> T:
    """Check one input against its type, failing the way the CLI reports.

    Args:
        kind: The adapter for the input's type.
        value: The value given.
        what: What the input is, for the message, such as ``--percentage``.

    Returns:
        The validated value.

    Raises:
        FlagvaneError: When the value breaks the type's rules.
    """
    try:
        return kind.validate_python(value)
    except ValidationError as exc:
        reasons = "; ".join(error["msg"] for error in exc.errors())
        msg = f"{what} is not valid: {reasons}"
        raise FlagvaneError(msg, f"Fix {what} and try again.") from exc


KEY: Final = TypeAdapter(Key)
"""Validates a key."""

PERCENTAGE: Final = TypeAdapter(Percentage)
"""Validates a rollout percentage."""

CONTEXT: Final = TypeAdapter(Context)
"""Validates an evaluation context."""

NAME: Final = TypeAdapter(Name)
"""Validates a display name."""

DESCRIPTION: Final = TypeAdapter(Description)
"""Validates a description."""

TAGS: Final = TypeAdapter(Tags)
"""Validates a tag list."""

LIMIT: Final = TypeAdapter(Limit)
"""Validates a page size."""

JSON_VALUE: Final = TypeAdapter(JsonValue)
"""Validates a JSON value."""
