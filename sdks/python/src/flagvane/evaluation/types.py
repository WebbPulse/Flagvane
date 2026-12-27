"""Typed shapes of the engine's inputs: flag configs, segments and evaluation contexts.

These mirror the JSON wire format used by the conformance fixtures under ``spec/conformance``.
The engine accepts any mapping and validates it, so these types document and check callers'
inputs without being required at runtime.
"""

from __future__ import annotations

from typing import Literal, TypeAlias, TypedDict

JSONValue: TypeAlias = bool | int | float | str | list["JSONValue"] | dict[str, "JSONValue"] | None

Operator = Literal[
    "eq",
    "in",
    "contains",
    "starts_with",
    "ends_with",
    "matches",
    "lt",
    "lte",
    "gt",
    "gte",
    "semver_eq",
    "semver_lt",
    "semver_lte",
    "semver_gt",
    "semver_gte",
    "before",
    "after",
    "segment_match",
]


class _ClauseRequired(TypedDict):
    """Required keys of a clause."""

    op: Operator
    values: list[JSONValue]


class ClauseConfig(_ClauseRequired, total=False):
    """One attribute test; a rule matches when all of its clauses match."""

    attribute: str
    context_kind: str
    negate: bool
    hashed: bool


class WeightedVariation(TypedDict):
    """A variation index and its weight in thousandths of a percent."""

    variation: int
    weight: int


class _RolloutRequired(TypedDict):
    """Required keys of a rollout."""

    variations: list[WeightedVariation]


class RolloutConfig(_RolloutRequired, total=False):
    """A percentage split whose weights sum to 100000."""

    bucket_by: str
    context_kind: str


class ServeConfig(TypedDict, total=False):
    """What to serve: exactly one of a fixed variation index or a rollout."""

    variation: int
    rollout: RolloutConfig


class _TargetRequired(TypedDict):
    """Required keys of an individual target."""

    values: list[str]
    variation: int


class TargetConfig(_TargetRequired, total=False):
    """Serves a variation to listed targeting keys of one context kind."""

    context_kind: str
    hashed: bool


class _RuleRequired(TypedDict):
    """Required keys of a targeting rule."""

    id: str
    clauses: list[ClauseConfig]


class RuleConfig(_RuleRequired, total=False):
    """A targeting rule: clauses plus exactly one of a variation or a rollout."""

    variation: int
    rollout: RolloutConfig


class PrerequisiteConfig(TypedDict):
    """Another flag that must be on and serving the given variation index."""

    key: str
    variation: int


class _FlagRequired(TypedDict):
    """Required keys of a flag config."""

    key: str
    on: bool
    salt: str
    variations: list[JSONValue]
    fallthrough: ServeConfig


class FlagConfig(_FlagRequired, total=False):
    """A flag's configuration in one environment."""

    off_variation: int | None
    targets: list[TargetConfig]
    rules: list[RuleConfig]
    prerequisites: list[PrerequisiteConfig]
    version: int


class SegmentRuleConfig(TypedDict):
    """A segment rule; the context is in the segment when all clauses match."""

    id: str
    clauses: list[ClauseConfig]


class SegmentConfig(TypedDict, total=False):
    """A reusable audience of included keys, excluded keys and rules."""

    key: str
    context_kind: str
    included: list[str]
    excluded: list[str]
    rules: list[SegmentRuleConfig]


class ContextPartConfig(TypedDict, total=False):
    """One kind's part of a multi-kind context."""

    targetingKey: str
    attributes: dict[str, JSONValue]


class SingleContextConfig(TypedDict, total=False):
    """A context of a single kind; ``kind`` defaults to ``user``."""

    kind: str
    targetingKey: str
    attributes: dict[str, JSONValue]


class MultiContextConfig(TypedDict):
    """A context carrying several kinds, such as a user and their org."""

    kind: Literal["multi"]
    contexts: dict[str, ContextPartConfig]


EvaluationContext: TypeAlias = SingleContextConfig | MultiContextConfig
