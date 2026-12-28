"""Request and response models of the management API: projects, environments and flags.

Every request body is validated here, at the boundary, before anything reaches storage. The
targeting shapes mirror the flag config of ``spec/snapshot/schema.json`` field for field, so a
stored flag environment renders into the evaluation engine's input without translation.
"""

import math
import re
from collections.abc import Sequence
from datetime import datetime
from typing import Annotated, Final, Literal, Self

from flagvane.evaluation import ErrorCode, Reason
from flagvane.evaluation.types import Operator
from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    JsonValue,
    StringConstraints,
    model_validator,
)
from pydantic.config import JsonDict
from pydantic.json_schema import SkipJsonSchema

from app.portable_regex import MAX_PATTERN_LENGTH, portable_source

KEY_PATTERN: Final = r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$"
"""A project, environment or flag key: 1 to 128 letters, digits, dots, underscores and hyphens.

The first character is a letter or digit. Keys become parts of DynamoDB keys, so the pattern
also keeps the ``#`` delimiter out of them.
"""

KEY_REGEX: Final = re.compile(KEY_PATTERN)
"""`KEY_PATTERN`, compiled."""

RESERVED_FLAG_KEYS: Final = frozenset({"archived", "new"})
"""Keys no new flag may take, in any letter case.

The console serves its own pages at ``flags/archived`` and ``flags/new`` and matches paths
without regard to case, so a flag with such a key could not be opened there.
"""

MAX_VARIATIONS: Final = 100
"""The most variations one flag may declare."""

ROLLOUT_TOTAL: Final = 100_000
"""What a rollout's weights sum to: one hundred percent in thousandths of a percent."""

MAX_TAGS: Final = 50
"""The most tags one flag may carry."""

MAX_TARGET_VALUES: Final = 10_000
"""The most targeting keys one individual target may list."""

MAX_CLAUSE_VALUES: Final = 1_000
"""The most operands one clause may list."""

UNSUPPORTED_PATTERN: Final = (
    "this matches pattern is not one the SDKs can run safely, so a flag using it would serve its default. "
    f"Use a string of at most {MAX_PATTERN_LENGTH} characters without \\s, backreferences, lookbehind, named "
    "groups or inline flags; write [ \\t\\n] instead of \\s. Repeat a single character or class instead of a "
    "group that already holds a repeat or |: a+ instead of (a+)+, [ab]* instead of (a|b)*. Where several "
    "repeats can match the same text, as in foo.*bar.*baz, start the pattern with ^ or split it into one "
    "clause per part."
)
"""What to write instead of a ``matches`` pattern that the SDKs refuse."""

MAX_TARGETS: Final = 500
"""The most individual targets one flag configuration may hold."""

MAX_RULES: Final = 500
"""The most rules one flag configuration may hold."""

MAX_PREREQUISITES: Final = 50
"""The most prerequisites one flag configuration may name."""

MAX_TARGETING_BYTES: Final = 256 * 1024
"""The largest serialized targeting accepted, in UTF-8 bytes.

Targeting is stored as one attribute of one DynamoDB item, which may not exceed 400 KB. This
leaves room for the rest of the item and for the growth of sealing the payload under the
org's key, so an accepted configuration always fits.
"""

ResourceKey = Annotated[str, StringConstraints(pattern=KEY_PATTERN)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Description = Annotated[str, StringConstraints(max_length=2000)]
Tag = Annotated[str, StringConstraints(pattern=KEY_PATTERN)]
NonEmpty = Annotated[str, StringConstraints(min_length=1)]
Version = Annotated[int, Field(ge=1)]
VariationIndex = Annotated[int, Field(ge=0)]
Weight = Annotated[int, Field(ge=0, le=ROLLOUT_TOTAL)]

FlagKind = Literal["boolean", "string", "number", "json"]


def is_valid_key(value: str) -> bool:
    """Whether a value is a valid project, environment or flag key.

    Args:
        value: The candidate key.

    Returns:
        True when it matches `KEY_PATTERN` in full.
    """
    return KEY_REGEX.fullmatch(value) is not None


def _refuse_reserved_flag_key(value: str) -> str:
    """Refuse a flag key that names one of the console's own pages.

    Args:
        value: The new flag's key.

    Returns:
        The key, unchanged.

    Raises:
        ValueError: When the key is in `RESERVED_FLAG_KEYS`, whatever its letter case.
    """
    if value.lower() in RESERVED_FLAG_KEYS:
        msg = f"The flag key {value!r} is reserved. Choose another key."
        raise ValueError(msg)
    return value


NewFlagKey = Annotated[ResourceKey, AfterValidator(_refuse_reserved_flag_key)]
"""The key of a flag being created. Stored flags and paths take any `ResourceKey`."""


class _Body(BaseModel):
    """A request body: unknown fields are refused and nothing is coerced, so ``"1"`` is not an index."""

    model_config = ConfigDict(extra="forbid", strict=True)


def _refuse_null(value: object) -> object:
    """Refuse an explicit ``null`` for a field that may only be omitted.

    Args:
        value: The field's raw input.

    Returns:
        The input, unchanged, for the field's own validation.

    Raises:
        ValueError: When the input is ``None``.
    """
    if value is None:
        msg = "May be omitted to keep the current value, but not null."
        raise ValueError(msg)
    return value


def _drop_omitted_defaults(schema: JsonDict) -> None:
    """Remove the ``null`` defaults of omittable fields from an update body's JSON schema.

    Omitting such a field keeps the stored value; ``null`` itself is refused, so the schema
    advertises neither a null type nor a null default.

    Args:
        schema: The model's JSON schema, changed in place.
    """
    properties = schema.get("properties")
    if not isinstance(properties, dict):
        return
    for field in properties.values():
        if isinstance(field, dict) and "default" in field and field["default"] is None:
            del field["default"]


NotNull: Final = BeforeValidator(_refuse_null)
"""Marks an update field that may be omitted but never set to ``null``."""


class ResourceCreate(_Body):
    """The fields every created resource takes.

    Attributes:
        key: The resource's immutable key, unique among its siblings.
        name: A human-readable name.
        description: A longer free-text description.
    """

    key: ResourceKey
    name: Name
    description: Description = ""


class ResourceUpdate(_Body):
    """The fields every resource update takes. Omitted fields keep their value; ``null`` is refused.

    Attributes:
        version: The version the caller last read; a stale one is refused with a 409.
        name: A new name.
        description: A new description.
    """

    model_config = ConfigDict(json_schema_extra=_drop_omitted_defaults)

    version: Version
    name: Annotated[Name | SkipJsonSchema[None], NotNull] = None
    description: Annotated[Description | SkipJsonSchema[None], NotNull] = None


class VersionedChange(_Body):
    """A body carrying only the version the caller last read, for archive and restore.

    Attributes:
        version: The version the caller last read; a stale one is refused with a 409.
    """

    version: Version


class Resource(BaseModel):
    """The fields every stored resource carries.

    Attributes:
        key: The resource's key.
        name: Its human-readable name.
        description: Its description.
        version: Incremented on every change, starting at 1.
        archived: Whether it is archived. Nothing is ever deleted.
        created_at: When it was created.
        updated_at: When it last changed.
    """

    key: ResourceKey
    name: str
    description: str
    version: Version
    archived: bool
    created_at: datetime
    updated_at: datetime


class ProjectCreate(ResourceCreate):
    """The body creating a project."""


class ProjectUpdate(ResourceUpdate):
    """The body updating a project."""


class Project(Resource):
    """A project: the flags of one product, shared across its environments."""


class EnvironmentCreate(ResourceCreate):
    """The body creating an environment in a project."""


class EnvironmentUpdate(ResourceUpdate):
    """The body updating an environment."""


class Environment(Resource):
    """An environment of a project, such as development, staging or production.

    Attributes:
        project_key: The project the environment belongs to.
    """

    project_key: ResourceKey


class Variation(_Body):
    """One value a flag can serve.

    Attributes:
        value: The served value, of the flag's kind.
        name: A human-readable label.
        description: A longer description.
    """

    value: JsonValue
    name: Annotated[str, StringConstraints(max_length=200)] = ""
    description: Description = ""


class FlagDefaults(_Body):
    """The variations a flag serves in an environment whose targeting was never saved.

    Attributes:
        on_variation: Served to everyone while the flag is on, the default fallthrough.
        off_variation: Served while the flag is off.
    """

    on_variation: VariationIndex
    off_variation: VariationIndex


def _matches_kind(kind: FlagKind, value: JsonValue) -> bool:
    """Whether a variation value is of the flag's kind.

    Args:
        kind: The flag's kind.
        value: The variation value.

    Returns:
        True when the value fits the kind; any JSON value fits ``json``.
    """
    if kind == "boolean":
        return isinstance(value, bool)
    if kind == "string":
        return isinstance(value, str)
    if kind == "number":
        return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)
    return True


def variation_problems(
    kind: FlagKind,
    variations: Sequence[Variation],
    defaults: FlagDefaults,
) -> list[tuple[tuple[str | int, ...], str]]:
    """Every way a flag's variations and defaults disagree with its kind and each other.

    Args:
        kind: The flag's kind.
        variations: The flag's variations.
        defaults: The flag's default variations.

    Returns:
        Each problem's location under the flag body and its message; empty when consistent.
    """
    problems: list[tuple[tuple[str | int, ...], str]] = [
        (("variations", index, "value"), f"A {kind} flag's variations must be {kind} values.")
        for index, variation in enumerate(variations)
        if not _matches_kind(kind, variation.value)
    ]
    count = len(variations)
    problems.extend(
        (("defaults", field), f"Variation index {index} is out of range for {count} variations.")
        for field, index in (("on_variation", defaults.on_variation), ("off_variation", defaults.off_variation))
        if index >= count
    )
    return problems


class FlagCreate(ResourceCreate):
    """The body creating a flag in a project.

    Attributes:
        key: The flag's immutable key, unique in its project and not one of `RESERVED_FLAG_KEYS`.
        kind: What the flag serves: boolean, string, number or any JSON.
        variations: The values the flag can serve, referenced by index.
        defaults: The variations served in an environment whose targeting was never saved.
        client_side: Whether client-side SDK keys may read the flag.
        tags: Free-form labels for filtering.
    """

    key: NewFlagKey
    kind: FlagKind
    variations: Annotated[list[Variation], Field(min_length=1, max_length=MAX_VARIATIONS)]
    defaults: FlagDefaults
    client_side: bool = False
    tags: Annotated[list[Tag], Field(max_length=MAX_TAGS)] = Field(default_factory=list[Tag])

    @model_validator(mode="after")
    def _check_variations(self) -> Self:
        """Refuse variations of the wrong kind and defaults outside them.

        Returns:
            The validated body.

        Raises:
            ValueError: When a variation or a default disagrees with the kind or the count.
        """
        problems = variation_problems(self.kind, self.variations, self.defaults)
        if problems:
            raise ValueError("; ".join(f"{'.'.join(map(str, loc))}: {message}" for loc, message in problems))
        return self


class FlagUpdate(ResourceUpdate):
    """The body updating a flag. Its key, kind and salt never change.

    Attributes:
        variations: The new variations. Existing ones may change value but none may be
            removed, because stored targeting refers to them by index.
        defaults: The new default variations.
        client_side: Whether client-side SDK keys may read the flag.
        tags: The new tags.
    """

    variations: Annotated[
        Annotated[list[Variation], Field(min_length=1, max_length=MAX_VARIATIONS)] | SkipJsonSchema[None], NotNull
    ] = None
    defaults: Annotated[FlagDefaults | SkipJsonSchema[None], NotNull] = None
    client_side: Annotated[bool | SkipJsonSchema[None], NotNull] = None
    tags: Annotated[Annotated[list[Tag], Field(max_length=MAX_TAGS)] | SkipJsonSchema[None], NotNull] = None


class Flag(Resource):
    """A flag, defined once per project and configured per environment.

    Attributes:
        project_key: The project the flag belongs to.
        kind: What the flag serves.
        variations: The values the flag can serve.
        defaults: The variations served in an environment whose targeting was never saved.
        client_side: Whether client-side SDK keys may read the flag.
        tags: Free-form labels.
        salt: The bucketing salt, fixed at creation so rollouts stay sticky.
    """

    project_key: ResourceKey
    kind: FlagKind
    variations: Annotated[list[Variation], Field(min_length=1, max_length=MAX_VARIATIONS)]
    defaults: FlagDefaults
    client_side: bool
    tags: list[Tag]
    salt: NonEmpty


class Clause(_Body):
    """One attribute test; a rule matches when all of its clauses match.

    Attributes:
        attribute: The context attribute tested; the engine defaults it to the targeting key.
        context_kind: The context kind tested; the engine defaults it to ``user``.
        op: The operator.
        values: The operands; the clause matches when any one does.
        negate: Whether to invert the result.
    """

    attribute: NonEmpty | None = None
    context_kind: NonEmpty | None = None
    op: Operator
    values: Annotated[list[JsonValue], Field(max_length=MAX_CLAUSE_VALUES)]
    negate: bool = False

    @model_validator(mode="after")
    def _check_patterns(self) -> Self:
        """Refuse a ``matches`` operand that the SDKs refuse to run.

        Returns:
            The validated clause.

        Raises:
            ValueError: When a ``matches`` operand is not a string every SDK runs.
        """
        if self.op != "matches":
            return self
        for index, value in enumerate(self.values):
            if not isinstance(value, str) or portable_source(value) is None:
                msg = f"values.{index}: {UNSUPPORTED_PATTERN}"
                raise ValueError(msg)
        return self


class WeightedVariation(_Body):
    """One bucket of a rollout.

    Attributes:
        variation: The variation index served in this bucket.
        weight: The bucket's share, in thousandths of a percent.
    """

    variation: VariationIndex
    weight: Weight


class Rollout(_Body):
    """A percentage split over variations.

    Attributes:
        variations: The buckets, whose weights sum to 100000.
        bucket_by: The attribute hashed for bucketing; the engine defaults it to the key.
        context_kind: The context kind bucketed on; the engine defaults it to ``user``.
    """

    variations: Annotated[list[WeightedVariation], Field(min_length=1)]
    bucket_by: NonEmpty | None = None
    context_kind: NonEmpty | None = None

    @model_validator(mode="after")
    def _check_total(self) -> Self:
        """Refuse weights that do not sum to one hundred percent.

        Returns:
            The validated rollout.

        Raises:
            ValueError: When the weights do not sum to `ROLLOUT_TOTAL`.
        """
        total = sum(bucket.weight for bucket in self.variations)
        if total != ROLLOUT_TOTAL:
            msg = f"Rollout weights must sum to {ROLLOUT_TOTAL}, got {total}."
            raise ValueError(msg)
        return self


class Serve(_Body):
    """What to serve: exactly one of a fixed variation index or a rollout.

    Attributes:
        variation: A fixed variation index.
        rollout: A percentage split.
    """

    variation: VariationIndex | None = None
    rollout: Rollout | None = None

    @model_validator(mode="after")
    def _check_exactly_one(self) -> Self:
        """Refuse a serve naming both or neither of a variation and a rollout.

        Returns:
            The validated serve.

        Raises:
            ValueError: When not exactly one is set.
        """
        if (self.variation is None) == (self.rollout is None):
            msg = "Set exactly one of variation and rollout."
            raise ValueError(msg)
        return self

    def indexes(self) -> list[tuple[tuple[str | int, ...], int]]:
        """Every variation index this serve refers to, with its location.

        Returns:
            Each index and where it sits under the serve.
        """
        if self.rollout is not None:
            return [
                (("rollout", "variations", position, "variation"), bucket.variation)
                for position, bucket in enumerate(self.rollout.variations)
            ]
        if self.variation is not None:
            return [(("variation",), self.variation)]
        return []


class Target(_Body):
    """Serves a variation to listed targeting keys of one context kind.

    Attributes:
        values: The targeting keys.
        variation: The variation index served to them.
        context_kind: The context kind; the engine defaults it to ``user``.
    """

    values: Annotated[list[str], Field(max_length=MAX_TARGET_VALUES)]
    variation: VariationIndex
    context_kind: NonEmpty | None = None


class Rule(Serve):
    """A targeting rule: clauses plus exactly one of a variation or a rollout.

    Attributes:
        id: The rule's id, unique within the flag.
        clauses: The clauses, all of which must match.
    """

    id: NonEmpty
    clauses: list[Clause]


class Prerequisite(_Body):
    """Another flag that must be on and serving the given variation.

    Attributes:
        key: The prerequisite flag's key.
        variation: The variation index it must serve.
    """

    key: NonEmpty
    variation: VariationIndex


class Targeting(_Body):
    """How a flag serves in one environment while on, and what it serves while off.

    This is the payload that carries rule operands and targeting keys, so it is stored as
    one field that can be sealed under the org's key.

    Attributes:
        off_variation: Served while the flag is off; ``None`` serves the caller's default.
        fallthrough: Served when no target or rule matches.
        targets: Individual targets, checked before rules.
        rules: Targeting rules, checked in order.
        prerequisites: Flags that must serve given variations first.
    """

    off_variation: VariationIndex | None = None
    fallthrough: Serve
    targets: Annotated[list[Target], Field(max_length=MAX_TARGETS)] = Field(default_factory=list[Target])
    rules: Annotated[list[Rule], Field(max_length=MAX_RULES)] = Field(default_factory=list[Rule])
    prerequisites: Annotated[list[Prerequisite], Field(max_length=MAX_PREREQUISITES)] = Field(
        default_factory=list[Prerequisite]
    )

    @model_validator(mode="after")
    def _check_rule_ids(self) -> Self:
        """Refuse two rules sharing an id.

        Returns:
            The validated targeting.

        Raises:
            ValueError: When a rule id repeats.
        """
        seen: set[str] = set()
        for rule in self.rules:
            if rule.id in seen:
                msg = f"Rule id {rule.id!r} is used more than once."
                raise ValueError(msg)
            seen.add(rule.id)
        return self

    @model_validator(mode="after")
    def _check_size(self) -> Self:
        """Refuse targeting too large to store.

        Returns:
            The validated targeting.

        Raises:
            ValueError: When its serialized form exceeds `MAX_TARGETING_BYTES`.
        """
        size = len(self.model_dump_json(exclude_none=True).encode())
        if size > MAX_TARGETING_BYTES:
            msg = f"Targeting is {size} bytes serialized; the most accepted is {MAX_TARGETING_BYTES}."
            raise ValueError(msg)
        return self

    def index_problems(self, count: int) -> list[tuple[tuple[str | int, ...], str]]:
        """Every variation index outside a flag's variations, with its location.

        Args:
            count: How many variations the flag has.

        Returns:
            Each out-of-range index's location under the targeting and its message.
        """
        located: list[tuple[tuple[str | int, ...], int]] = []
        if self.off_variation is not None:
            located.append((("off_variation",), self.off_variation))
        located.extend((("fallthrough", *loc), index) for loc, index in self.fallthrough.indexes())
        located.extend(
            (("targets", position, "variation"), target.variation) for position, target in enumerate(self.targets)
        )
        for position, rule in enumerate(self.rules):
            located.extend((("rules", position, *loc), index) for loc, index in rule.indexes())
        return [
            (loc, f"Variation index {index} is out of range for {count} variations.")
            for loc, index in located
            if index >= count
        ]


class FlagEnvironment(BaseModel):
    """A flag's configuration in one environment.

    Attributes:
        project_key: The project.
        environment_key: The environment.
        flag_key: The flag.
        on: Whether the flag is on in the environment.
        targeting: How it serves there.
        version: Incremented on every change; 0 until the configuration is first saved.
        updated_at: When it last changed, or ``None`` before it was first saved.
    """

    project_key: ResourceKey
    environment_key: ResourceKey
    flag_key: ResourceKey
    on: bool
    targeting: Targeting
    version: Annotated[int, Field(ge=0)]
    updated_at: datetime | None


class FlagEnvironmentUpdate(_Body):
    """The body replacing a flag's configuration in one environment.

    Attributes:
        version: The version the caller last read, 0 for a configuration never saved; a
            stale one is refused with a 409.
        on: Whether the flag is on.
        targeting: How it serves.
    """

    version: Annotated[int, Field(ge=0)]
    on: bool
    targeting: Targeting


class ProjectPage(BaseModel):
    """One page of projects.

    Attributes:
        items: The page's projects.
        cursor: Pass back as ``cursor`` for the next page; ``None`` when there are no more.
    """

    items: list[Project]
    cursor: str | None


class EnvironmentPage(BaseModel):
    """One page of environments.

    Attributes:
        items: The page's environments.
        cursor: Pass back as ``cursor`` for the next page; ``None`` when there are no more.
    """

    items: list[Environment]
    cursor: str | None


class FlagPage(BaseModel):
    """One page of flags.

    Attributes:
        items: The page's flags.
        cursor: Pass back as ``cursor`` for the next page; ``None`` when there are no more.
    """

    items: list[Flag]
    cursor: str | None


SdkKeyKind = Literal["server", "client"]
"""What an SDK key may read: a server key reads every flag, a client key only client-side ones."""

SDK_KEY_ID_PATTERN: Final = r"^[0-9a-f]{32}$"
"""An SDK key's id: the revoke handle, never the secret or its hash."""


class SdkKeyCreate(_Body):
    """A request to mint an SDK key for one environment.

    Attributes:
        kind: Whether it is a server or a client key.
        name: A label to recognise the key by in a list.
    """

    kind: SdkKeyKind
    name: Name


class SdkKey(BaseModel):
    """An SDK key as listed. Never carries the secret or its hash.

    Attributes:
        id: The key's id, which revokes it.
        kind: Whether it is a server or a client key.
        name: Its label.
        prefix: The secret's first characters, to recognise it by.
        project_key: The project it reads.
        environment_key: The environment it reads.
        created_at: When it was minted.
        created_by: The user who minted it.
        revoked_at: When it was revoked, or ``None`` while it works.
    """

    id: str
    kind: SdkKeyKind
    name: str
    prefix: str
    project_key: str
    environment_key: str
    created_at: datetime
    created_by: str | None
    revoked_at: datetime | None


class MintedSdkKey(SdkKey):
    """A freshly minted SDK key, the one response that carries its secret.

    Attributes:
        secret: The key itself. Only its hash is stored, so it cannot be shown again.
    """

    secret: str


class SdkKeyPage(BaseModel):
    """One page of an environment's SDK keys, revoked ones included, oldest first.

    Attributes:
        items: The page's keys.
        cursor: Pass back as ``cursor`` for the next page; ``None`` when there are no more.
    """

    items: list[SdkKey]
    cursor: str | None


MAX_CONTEXT_ATTRIBUTES: Final = 200
"""The most top-level attributes an evaluation context may carry."""

MAX_CONTEXT_STRING_BYTES: Final = 1024
"""The most UTF-8 bytes any string in an evaluation context, key or value, may hold."""


def _oversized_string(value: JsonValue) -> bool:
    """Report whether a JSON value holds a string, key or value, over the context cap.

    Args:
        value: The JSON value.

    Returns:
        Whether any string in it is longer than ``MAX_CONTEXT_STRING_BYTES`` in UTF-8.
    """
    pending: list[JsonValue] = [value]
    while pending:
        current = pending.pop()
        if isinstance(current, str):
            if len(current.encode()) > MAX_CONTEXT_STRING_BYTES:
                return True
        elif isinstance(current, list):
            pending.extend(current)
        elif isinstance(current, dict):
            pending.extend(current.keys())
            pending.extend(current.values())
    return False


def _cap_context_strings(context: dict[str, JsonValue]) -> dict[str, JsonValue]:
    """Refuse an evaluation context that carries an oversized string.

    Args:
        context: The evaluation context.

    Returns:
        The context, unchanged.

    Raises:
        ValueError: When a string in the context is over ``MAX_CONTEXT_STRING_BYTES``.
    """
    if _oversized_string(context):
        msg = f"Every string in an evaluation context must be at most {MAX_CONTEXT_STRING_BYTES} bytes."
        raise ValueError(msg)
    return context


class EvaluationRequest(_Body):
    """A request to evaluate one flag for one context in the SDK key's environment.

    Attributes:
        flag_key: The flag to evaluate.
        context: The evaluation context, shaped like the SDKs' ``EvaluationContext``. The
            engine validates it, so a malformed context yields an ``ERROR`` result, not a 422,
            but a string over ``MAX_CONTEXT_STRING_BYTES`` is refused with a 422.
    """

    flag_key: ResourceKey
    context: Annotated[
        dict[str, JsonValue],
        Field(max_length=MAX_CONTEXT_ATTRIBUTES),
        AfterValidator(_cap_context_strings),
    ]


class Evaluation(BaseModel):
    """The result of evaluating one flag, as the SDKs' local evaluation would return it.

    Attributes:
        flag_key: The flag evaluated.
        value: The served variation's value, or ``None`` when no variation is served.
        variation_index: The served variation's index, or ``None`` when no variation is served.
        reason: The OpenFeature resolution reason; present on every result.
        rule_id: The id of the matching rule, when a rule decided the result.
        error_code: Why evaluation failed, set only when ``reason`` is ``ERROR``.
        prerequisite_key: The first prerequisite that was not met, when one turned the flag off.
        flag_version: The version of the flag's configuration that was evaluated, 0 when the
            flag was never configured in the environment.
    """

    flag_key: str
    value: JsonValue
    variation_index: int | None
    reason: Reason
    rule_id: str | None
    error_code: ErrorCode | None
    prerequisite_key: str | None
    flag_version: int
