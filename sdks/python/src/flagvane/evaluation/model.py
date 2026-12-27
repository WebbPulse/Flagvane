"""Validated, immutable forms of flags, segments and contexts, parsed from untrusted mappings."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, NoReturn, TypeAlias

from flagvane.evaluation.bucketing import BUCKET_COUNT
from flagvane.evaluation.hashing import is_digest, value_digest
from flagvane.evaluation.operators import build_predicate, is_number
from flagvane.evaluation.result import EvaluationError

if TYPE_CHECKING:
    from flagvane.evaluation.result import ErrorCode
    from flagvane.evaluation.types import JSONValue

DEFAULT_CONTEXT_KIND: Final = "user"
TARGETING_KEY_ATTRIBUTE: Final = "key"
MULTI_KIND: Final = "multi"
_SEGMENT_MATCH: Final = "segment_match"
_HASHABLE_OPS: Final = frozenset({"eq", "in"})


@dataclass(frozen=True)
class WeightedIndex:
    """A rollout bucket range's variation.

    Attributes:
        variation: The variation index served.
        weight: Its share in thousandths of a percent.
    """

    variation: int
    weight: int


@dataclass(frozen=True)
class Rollout:
    """A percentage split over variations.

    Attributes:
        context_kind: The context kind whose attribute is bucketed.
        bucket_by: The attribute bucketed; ``key`` means the targeting key.
        variations: The weighted variations in bucket order; weights sum to 100000.
    """

    context_kind: str
    bucket_by: str
    variations: tuple[WeightedIndex, ...]


Serve: TypeAlias = "int | Rollout"


@dataclass(frozen=True)
class Clause:
    """A parsed clause.

    Attributes:
        context_kind: The context kind whose attribute is tested.
        attribute: The attribute tested; empty for ``segment_match``.
        negate: Whether a match is inverted.
        segment_keys: The segments tested by ``segment_match``; empty otherwise.
        predicate: The test applied to one attribute value; ``None`` for ``segment_match``.
    """

    context_kind: str
    attribute: str
    negate: bool
    segment_keys: tuple[str, ...]
    predicate: Callable[[object], bool] | None


@dataclass(frozen=True)
class Target:
    """An individual target list.

    Attributes:
        context_kind: The context kind whose targeting key is checked.
        values: The targeting keys served this variation, or their digests when ``hashed``.
        variation: The variation index served.
        hashed: Whether ``values`` holds digests under the snapshot's ``hash_salt``.
    """

    context_kind: str
    values: frozenset[str]
    variation: int
    hashed: bool = False


@dataclass(frozen=True)
class Rule:
    """A parsed targeting rule.

    Attributes:
        id: The rule's stable id, reported as ``rule_id``.
        clauses: The clauses, all of which must match.
        serve: What the rule serves.
    """

    id: str
    clauses: tuple[Clause, ...]
    serve: Serve


@dataclass(frozen=True)
class Prerequisite:
    """A parsed prerequisite.

    Attributes:
        key: The prerequisite flag's key.
        variation: The variation index the prerequisite flag must serve.
    """

    key: str
    variation: int


@dataclass(frozen=True)
class Flag:
    """A parsed flag config.

    Attributes:
        key: The flag key.
        on: Whether targeting is on.
        salt: The bucketing salt.
        variations: The variation values.
        off_variation: The index served when off, or ``None`` to serve nothing.
        fallthrough: What is served when no target or rule matches.
        targets: The individual target lists.
        rules: The targeting rules, in order.
        prerequisites: The prerequisite flags, in order.
    """

    key: str
    on: bool
    salt: str
    variations: tuple[JSONValue, ...]
    off_variation: int | None
    fallthrough: Serve
    targets: tuple[Target, ...]
    rules: tuple[Rule, ...]
    prerequisites: tuple[Prerequisite, ...]


@dataclass(frozen=True)
class SegmentRule:
    """A parsed segment rule.

    Attributes:
        id: The rule's id.
        clauses: The clauses, all of which must match.
    """

    id: str
    clauses: tuple[Clause, ...]


@dataclass(frozen=True)
class Segment:
    """A parsed segment.

    Attributes:
        context_kind: The context kind whose targeting key is listed.
        included: Targeting keys always in the segment.
        excluded: Targeting keys never in the segment unless included.
        rules: Rules that put a context in the segment.
    """

    context_kind: str
    included: frozenset[str]
    excluded: frozenset[str]
    rules: tuple[SegmentRule, ...]


@dataclass(frozen=True)
class ContextPart:
    """One kind's part of a context.

    Attributes:
        targeting_key: The targeting key, if any.
        attributes: The custom attributes.
    """

    targeting_key: str | None
    attributes: Mapping[str, object]

    def lookup(self, attribute: str) -> object | None:
        """Read an attribute; ``key`` reads the targeting key.

        Args:
            attribute: The attribute name.

        Returns:
            The value, or ``None`` when it is absent or null.
        """
        if attribute == TARGETING_KEY_ATTRIBUTE:
            return self.targeting_key
        return self.attributes.get(attribute)


def _as_mapping(value: object, code: ErrorCode) -> Mapping[str, object]:
    """Require a value to be a mapping with string keys.

    Args:
        value: The candidate value.
        code: The error code when it is not.

    Returns:
        The mapping.

    Raises:
        EvaluationError: The value is not a mapping with string keys.
    """
    if not isinstance(value, Mapping) or not all(isinstance(key, str) for key in value):
        raise EvaluationError(code)
    return value


@dataclass(frozen=True)
class _Fields:
    """Typed accessors over one untrusted mapping; absent and null fields read the same.

    Attributes:
        data: The mapping.
        code: The error code raised on a missing or mistyped field.
    """

    data: Mapping[str, object]
    code: ErrorCode

    @classmethod
    def of(cls, value: object, code: ErrorCode) -> _Fields:
        """Wrap a value that must be a mapping.

        Args:
            value: The candidate value.
            code: The error code for this mapping and its fields.

        Returns:
            The accessor.
        """
        return cls(_as_mapping(value, code), code)

    def fail(self) -> NoReturn:
        """Abandon parsing.

        Raises:
            EvaluationError: Always, with this accessor's code.
        """
        raise EvaluationError(self.code)

    def get(self, name: str) -> object | None:
        """Read a raw field.

        Args:
            name: The field name.

        Returns:
            The value, or ``None`` when absent or null.
        """
        return self.data.get(name)

    def string(self, name: str, default: str | None = None) -> str:
        """Read a non-empty string field.

        Args:
            name: The field name.
            default: The value when absent; ``None`` makes the field required.

        Returns:
            The string.
        """
        value = self.get(name)
        if value is None and default is not None:
            return default
        if not isinstance(value, str) or not value:
            self.fail()
        return value

    def text(self, name: str) -> str:
        """Read a required string field that may be empty.

        Args:
            name: The field name.

        Returns:
            The string.
        """
        value = self.get(name)
        if not isinstance(value, str):
            self.fail()
        return value

    def boolean(self, name: str, *, default: bool | None = None) -> bool:
        """Read a boolean field.

        Args:
            name: The field name.
            default: The value when absent; ``None`` makes the field required.

        Returns:
            The boolean.
        """
        value = self.get(name)
        if value is None and default is not None:
            return default
        if not isinstance(value, bool):
            self.fail()
        return value

    def integer(self, name: str, *, minimum: int = 0, limit: int | None = None) -> int:
        """Read a required integer field within a range.

        Args:
            name: The field name.
            minimum: The smallest allowed value.
            limit: One past the largest allowed value, or ``None`` for no upper bound.

        Returns:
            The integer.
        """
        value = self.get(name)
        if not isinstance(value, int) or isinstance(value, bool) or value < minimum:
            self.fail()
        if limit is not None and value >= limit:
            self.fail()
        return value

    def items(self, name: str, *, required: bool = False) -> list[object]:
        """Read a list field.

        Args:
            name: The field name.
            required: Whether an absent field is an error rather than an empty list.

        Returns:
            The list's items.
        """
        value = self.get(name)
        if value is None and not required:
            return []
        if not isinstance(value, list):
            self.fail()
        return list(value)

    def strings(self, name: str) -> list[str]:
        """Read an optional list of strings.

        Args:
            name: The field name.

        Returns:
            The strings, empty when absent.
        """
        result: list[str] = []
        for item in self.items(name):
            if not isinstance(item, str):
                self.fail()
            result.append(item)
        return result


def _json_value(value: object, code: ErrorCode) -> JSONValue:
    """Validate and copy a JSON value.

    Args:
        value: The candidate value.
        code: The error code when it is not JSON.

    Returns:
        The value as JSON.

    Raises:
        EvaluationError: The value is not representable as JSON.
    """
    if value is None or isinstance(value, (str, bool)):
        return value
    if is_number(value):
        return value
    if isinstance(value, list):
        return [_json_value(item, code) for item in value]
    return {key: _json_value(item, code) for key, item in _as_mapping(value, code).items()}


def _parse_rollout(value: object, variation_count: int, code: ErrorCode) -> Rollout:
    """Parse a rollout.

    Args:
        value: The raw rollout.
        variation_count: The number of variations the flag defines.
        code: The error code for malformed input.

    Returns:
        The rollout.
    """
    fields = _Fields.of(value, code)
    weighted: list[WeightedIndex] = []
    for item in fields.items("variations", required=True):
        entry = _Fields.of(item, code)
        weighted.append(
            WeightedIndex(
                variation=entry.integer("variation", limit=variation_count),
                weight=entry.integer("weight", limit=BUCKET_COUNT + 1),
            )
        )
    if sum(entry.weight for entry in weighted) != BUCKET_COUNT:
        fields.fail()
    return Rollout(
        context_kind=fields.string("context_kind", DEFAULT_CONTEXT_KIND),
        bucket_by=fields.string("bucket_by", TARGETING_KEY_ATTRIBUTE),
        variations=tuple(weighted),
    )


def _parse_serve(fields: _Fields, variation_count: int) -> Serve:
    """Parse the exactly-one-of ``variation`` or ``rollout`` fields.

    Args:
        fields: The rule or fallthrough.
        variation_count: The number of variations the flag defines.

    Returns:
        The fixed variation index, or the rollout.
    """
    has_variation = fields.get("variation") is not None
    has_rollout = fields.get("rollout") is not None
    if has_variation == has_rollout:
        fields.fail()
    if has_variation:
        return fields.integer("variation", limit=variation_count)
    return _parse_rollout(fields.get("rollout"), variation_count, fields.code)


def _digests(fields: _Fields, hash_salt: str | None) -> frozenset[str]:
    """Read a hashed list of digests, which needs the snapshot's salt to be matched.

    Args:
        fields: The target or clause.
        hash_salt: The snapshot's ``hash_salt``, if it has one.

    Returns:
        The digests.
    """
    values = fields.items("values", required=True)
    if hash_salt is None or not all(is_digest(item) for item in values):
        fields.fail()
    return frozenset(str(item) for item in values)


def _hashed_predicate(op: str, fields: _Fields, hash_salt: str | None) -> Callable[[object], bool]:
    """Build the predicate of a hashed ``eq`` or ``in`` clause.

    Args:
        op: The operator.
        fields: The clause.
        hash_salt: The snapshot's ``hash_salt``, if it has one.

    Returns:
        A predicate true when the attribute's digest is one of the clause's digests.
    """
    if op not in _HASHABLE_OPS:
        fields.fail()
    digests = _digests(fields, hash_salt)
    if op == "eq" and len(fields.items("values")) != 1:
        fields.fail()
    salt = hash_salt or ""
    return lambda attribute: value_digest(salt, attribute) in digests


def _parse_clause(value: object, code: ErrorCode, hash_salt: str | None) -> Clause:
    """Parse a clause and compile its predicate.

    Args:
        value: The raw clause.
        code: The error code for malformed input.
        hash_salt: The snapshot's ``hash_salt``, which hashed clauses need.

    Returns:
        The clause.
    """
    fields = _Fields.of(value, code)
    op = fields.string("op")
    values = fields.items("values", required=True)
    context_kind = fields.string("context_kind", DEFAULT_CONTEXT_KIND)
    negate = fields.boolean("negate", default=False)
    if fields.boolean("hashed", default=False):
        return Clause(
            context_kind=context_kind,
            attribute=fields.string("attribute"),
            negate=negate,
            segment_keys=(),
            predicate=_hashed_predicate(op, fields, hash_salt),
        )
    if op == _SEGMENT_MATCH:
        return Clause(
            context_kind=context_kind,
            attribute="",
            negate=negate,
            segment_keys=tuple(fields.strings("values")),
            predicate=None,
        )
    return Clause(
        context_kind=context_kind,
        attribute=fields.string("attribute"),
        negate=negate,
        segment_keys=(),
        predicate=build_predicate(op, values, code),
    )


def _parse_clauses(fields: _Fields, hash_salt: str | None) -> tuple[Clause, ...]:
    """Parse a rule's required clause list.

    Args:
        fields: The rule.
        hash_salt: The snapshot's ``hash_salt``, which hashed clauses need.

    Returns:
        The clauses.
    """
    return tuple(_parse_clause(item, fields.code, hash_salt) for item in fields.items("clauses", required=True))


def _unique_ids(ids: list[str], fields: _Fields) -> None:
    """Require rule ids to be unique within their list.

    Args:
        ids: The ids.
        fields: The owning flag or segment, for its error code.
    """
    if len(set(ids)) != len(ids):
        fields.fail()


def parse_flag(value: object, hash_salt: str | None = None) -> Flag:
    """Validate a flag config in full.

    Args:
        value: The raw flag config.
        hash_salt: The snapshot's ``hash_salt``; a hashed target or clause without one is malformed.

    Returns:
        The flag.

    Raises:
        EvaluationError: ``MALFORMED_FLAG`` when any part of the flag is invalid.
    """
    code: ErrorCode = "MALFORMED_FLAG"
    fields = _Fields.of(value, code)
    variations = tuple(_json_value(item, code) for item in fields.items("variations", required=True))
    if not variations:
        fields.fail()
    count = len(variations)
    off_variation = None if fields.get("off_variation") is None else fields.integer("off_variation", limit=count)
    targets: list[Target] = []
    for item in fields.items("targets"):
        target = _Fields.of(item, code)
        hashed = target.boolean("hashed", default=False)
        targets.append(
            Target(
                context_kind=target.string("context_kind", DEFAULT_CONTEXT_KIND),
                values=_digests(target, hash_salt) if hashed else frozenset(target.strings("values")),
                variation=target.integer("variation", limit=count),
                hashed=hashed,
            )
        )
    rules: list[Rule] = []
    for item in fields.items("rules"):
        rule = _Fields.of(item, code)
        rules.append(
            Rule(id=rule.string("id"), clauses=_parse_clauses(rule, hash_salt), serve=_parse_serve(rule, count))
        )
    _unique_ids([rule.id for rule in rules], fields)
    prerequisites: list[Prerequisite] = []
    for item in fields.items("prerequisites"):
        prerequisite = _Fields.of(item, code)
        prerequisites.append(Prerequisite(key=prerequisite.string("key"), variation=prerequisite.integer("variation")))
    return Flag(
        key=fields.string("key"),
        on=fields.boolean("on"),
        salt=fields.text("salt"),
        variations=variations,
        off_variation=off_variation,
        fallthrough=_parse_serve(_Fields.of(fields.get("fallthrough"), code), count),
        targets=tuple(targets),
        rules=tuple(rules),
        prerequisites=tuple(prerequisites),
    )


def parse_segment(value: object, hash_salt: str | None = None) -> Segment:
    """Validate a segment in full.

    Args:
        value: The raw segment.
        hash_salt: The snapshot's ``hash_salt``; a hashed clause without one is malformed.

    Returns:
        The segment.

    Raises:
        EvaluationError: ``MALFORMED_SEGMENT`` when any part of the segment is invalid.
    """
    code: ErrorCode = "MALFORMED_SEGMENT"
    fields = _Fields.of(value, code)
    rules: list[SegmentRule] = []
    for item in fields.items("rules"):
        rule = _Fields.of(item, code)
        rules.append(SegmentRule(id=rule.string("id"), clauses=_parse_clauses(rule, hash_salt)))
    _unique_ids([rule.id for rule in rules], fields)
    return Segment(
        context_kind=fields.string("context_kind", DEFAULT_CONTEXT_KIND),
        included=frozenset(fields.strings("included")),
        excluded=frozenset(fields.strings("excluded")),
        rules=tuple(rules),
    )


def _parse_context_part(value: object) -> ContextPart:
    """Parse one kind's part of a context.

    Args:
        value: The raw part, with optional ``targetingKey`` and ``attributes``.

    Returns:
        The part.
    """
    fields = _Fields.of(value, "INVALID_CONTEXT")
    targeting_key = None if fields.get("targetingKey") is None else fields.text("targetingKey")
    attributes = fields.get("attributes")
    return ContextPart(
        targeting_key=targeting_key,
        attributes={} if attributes is None else _as_mapping(attributes, "INVALID_CONTEXT"),
    )


def parse_context(value: object) -> dict[str, ContextPart]:
    """Validate a single-kind or multi-kind context.

    Args:
        value: The raw context.

    Returns:
        The context's parts keyed by kind.

    Raises:
        EvaluationError: ``INVALID_CONTEXT`` when the context is invalid.
    """
    fields = _Fields.of(value, "INVALID_CONTEXT")
    kind = fields.string("kind", DEFAULT_CONTEXT_KIND)
    if kind != MULTI_KIND:
        return {kind: _parse_context_part(value)}
    contexts = _as_mapping(fields.get("contexts"), "INVALID_CONTEXT")
    if not contexts or MULTI_KIND in contexts or "" in contexts:
        fields.fail()
    return {part_kind: _parse_context_part(part) for part_kind, part in contexts.items()}
