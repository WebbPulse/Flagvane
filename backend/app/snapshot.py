"""Render stored flags as flag configs and whole-environment config snapshots.

`flag_config` produces the ``flag`` shape of ``spec/snapshot/schema.json``, exactly what the
evaluation engine in the SDKs consumes. `environment_snapshot` assembles a whole environment's
snapshot for a server or a client key, and `encode_snapshot` serializes it canonically with the
strong, content-addressed ETag the config endpoint and the published S3 objects carry.

A server snapshot is schema version 1. A client snapshot, which anyone holding the public client
key can read, is schema version 2: it holds only client-side flags and the segments they reach,
no segment member lists, and its targets and ``eq`` and ``in`` clauses list keyed digests of
their values instead of the values, so targeted users and allowlists are never published.
"""

import hashlib
import hmac
import json
import math
import re
import struct
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Final, Literal, NotRequired, TypedDict

from flagvane.evaluation.types import (
    ClauseConfig,
    FlagConfig,
    JSONValue,
    PrerequisiteConfig,
    RolloutConfig,
    RuleConfig,
    SegmentConfig,
    SegmentRuleConfig,
    ServeConfig,
    TargetConfig,
    WeightedVariation,
)

from app.models import Clause, Flag, FlagEnvironment, Rollout, Rule, Serve, Target

SCHEMA_VERSION: Final = 1
"""The server snapshot wire format's major version."""

CLIENT_SCHEMA_VERSION: Final = 2
"""The client snapshot wire format's major version, which adds ``hash_salt`` and hashed values."""

HASHED_OPS: Final = frozenset({"eq", "in"})
"""The clause operators whose values a client snapshot hashes."""

_SEGMENT_MATCH: Final = "segment_match"
_HASH_SALT_CONTEXT: Final = b"flagvane client snapshot hash salt"
_SURROGATES: Final = re.compile(r"[\ud800-\udfff]")

type SnapshotVariant = Literal["server", "client"]
"""Which keys a snapshot is for: a client snapshot holds only what a client key may read."""

SNAPSHOT_VARIANTS: Final[tuple[SnapshotVariant, ...]] = ("server", "client")
"""Every snapshot variant, in publishing order."""


class HashedClauseConfig(ClauseConfig, total=False):
    """A clause of a client snapshot, whose ``eq`` and ``in`` values may be digests."""

    hashed: bool


class HashedTargetConfig(TargetConfig, total=False):
    """A target of a client snapshot, whose values are digests of the targeting keys."""

    hashed: bool


class ConfigSnapshot(TypedDict):
    """A whole environment's config, the document of ``spec/snapshot/schema.json``.

    Attributes:
        schema_version: The wire format's major version: 1 for a server, 2 for a client snapshot.
        hash_salt: The client snapshot's key for hashed values.
        version: The environment's config version; it grows with every flag change.
        project: The project key.
        environment: The environment key.
        flags: Flag configs keyed by flag key.
        segments: Segment configs keyed by segment key.
    """

    schema_version: Literal[1, 2]
    hash_salt: NotRequired[str]
    version: int
    project: str
    environment: str
    flags: dict[str, FlagConfig]
    segments: dict[str, SegmentConfig]


@dataclass(frozen=True, slots=True)
class EncodedSnapshot:
    """A snapshot serialized canonically, with the hash that addresses its content.

    Attributes:
        body: The canonical JSON bytes: sorted keys, no insignificant whitespace.
        digest: The hex SHA-256 of ``body``.
    """

    body: bytes
    digest: str

    @property
    def etag(self) -> str:
        """The strong ETag of the body: its quoted digest."""
        return f'"{self.digest}"'


def _rollout(rollout: Rollout) -> RolloutConfig:
    """Render a rollout.

    Args:
        rollout: The rollout.

    Returns:
        Its config.
    """
    config: RolloutConfig = {
        "variations": [
            WeightedVariation(variation=bucket.variation, weight=bucket.weight) for bucket in rollout.variations
        ]
    }
    if rollout.bucket_by is not None:
        config["bucket_by"] = rollout.bucket_by
    if rollout.context_kind is not None:
        config["context_kind"] = rollout.context_kind
    return config


def _serve(serve: Serve) -> ServeConfig:
    """Render a serve.

    Args:
        serve: The serve.

    Returns:
        Its config: a variation or a rollout.
    """
    if serve.rollout is not None:
        return {"rollout": _rollout(serve.rollout)}
    if serve.variation is not None:
        return {"variation": serve.variation}
    return {}


def _clause(clause: Clause) -> ClauseConfig:
    """Render a clause.

    Args:
        clause: The clause.

    Returns:
        Its config.
    """
    values: list[JSONValue] = list(clause.values)
    config: ClauseConfig = {"op": clause.op, "values": values}
    if clause.attribute is not None:
        config["attribute"] = clause.attribute
    if clause.context_kind is not None:
        config["context_kind"] = clause.context_kind
    if clause.negate:
        config["negate"] = True
    return config


def _rule(rule: Rule) -> RuleConfig:
    """Render a rule.

    Args:
        rule: The rule.

    Returns:
        Its config.
    """
    config: RuleConfig = {"id": rule.id, "clauses": [_clause(clause) for clause in rule.clauses]}
    if rule.rollout is not None:
        config["rollout"] = _rollout(rule.rollout)
    elif rule.variation is not None:
        config["variation"] = rule.variation
    return config


def _target(target: Target) -> TargetConfig:
    """Render a target.

    Args:
        target: The target.

    Returns:
        Its config.
    """
    config: TargetConfig = {"values": list(target.values), "variation": target.variation}
    if target.context_kind is not None:
        config["context_kind"] = target.context_kind
    return config


def flag_config(flag: Flag, configuration: FlagEnvironment) -> FlagConfig:
    """Render a flag in one environment as the engine's flag config.

    Args:
        flag: The flag definition.
        configuration: The flag's configuration in the environment.

    Returns:
        The flag config of ``spec/snapshot/schema.json``.
    """
    targeting = configuration.targeting
    variations: list[JSONValue] = [variation.value for variation in flag.variations]
    return {
        "key": flag.key,
        "on": configuration.on,
        "salt": flag.salt,
        "variations": variations,
        "off_variation": targeting.off_variation,
        "fallthrough": _serve(targeting.fallthrough),
        "targets": [_target(target) for target in targeting.targets],
        "rules": [_rule(rule) for rule in targeting.rules],
        "prerequisites": [
            PrerequisiteConfig(key=prerequisite.key, variation=prerequisite.variation)
            for prerequisite in targeting.prerequisites
        ],
        "version": configuration.version,
    }


def client_hash_salt(org_id: str, project_key: str, environment_key: str) -> str:
    """Derive an environment's client snapshot hash salt.

    The salt is published in the client snapshot, so it is not a secret. It differs per
    environment, so digests cannot be precomputed once for every customer or correlated across
    environments, and it is stable, so an unchanged config keeps its content address.

    Args:
        org_id: The org.
        project_key: The project.
        environment_key: The environment.

    Returns:
        The salt: a lowercase hex HMAC-SHA256.
    """
    scope = json.dumps([org_id, project_key, environment_key], separators=(",", ":")).encode()
    return hmac.new(_HASH_SALT_CONTEXT, scope, hashlib.sha256).hexdigest()


def _tagged(value: JSONValue) -> str | None:
    """Encode a scalar with its JSON type, as ``spec/snapshot/schema.json`` specifies.

    Args:
        value: The clause or target value.

    Returns:
        The tagged encoding, or ``None`` for a value no context value can equal.
    """
    if isinstance(value, bool):
        return "b:true" if value else "b:false"
    if isinstance(value, str):
        return f"s:{value}"
    if isinstance(value, int | float) and math.isfinite(value):
        return f"n:{struct.pack('>d', float(value) + 0.0).hex()}"
    return None


def value_digest(salt: str, value: JSONValue) -> str | None:
    """Digest a value the way the SDKs digest a context value before matching it.

    Args:
        salt: The client snapshot's hash salt.
        value: The clause or target value.

    Returns:
        The lowercase hex HMAC-SHA256 of the value's tagged encoding, or ``None`` when the
        value is not a string, boolean or finite number.
    """
    tagged = _tagged(value)
    if tagged is None:
        return None
    message = _SURROGATES.sub("\ufffd", tagged).encode()
    return hmac.new(_SURROGATES.sub("\ufffd", salt).encode(), message, hashlib.sha256).hexdigest()


def _digests(salt: str, values: Iterable[JSONValue], *, distinct: bool) -> list[JSONValue]:
    """Digest a list of values.

    A value that cannot be hashed, such as an object, becomes ``null``: the SDKs refuse a
    hashed list holding anything but digests, just as they refuse such a value unhashed.

    Args:
        salt: The hash salt.
        values: The values.
        distinct: Whether to drop duplicate digests; an ``eq`` clause keeps its value count,
            since more than one value makes it malformed.

    Returns:
        The digests, sorted so their order reveals nothing about the values, then any ``null``.
    """
    digests = [value_digest(salt, value) for value in values]
    present = [digest for digest in digests if digest is not None]
    ordered: list[str] = sorted(set(present) if distinct else present)
    unhashable: list[JSONValue] = [None] * (len(digests) - len(present))
    return [*ordered, *unhashable]


def _digests_of_keys(salt: str, keys: Iterable[str]) -> list[str]:
    """Digest a target's targeting keys.

    Args:
        salt: The hash salt.
        keys: The targeting keys.

    Returns:
        The sorted, distinct digests.
    """
    return sorted({f"{value_digest(salt, key)}" for key in keys})


def _client_clause(clause: ClauseConfig, salt: str) -> ClauseConfig:
    """Hash an ``eq`` or ``in`` clause's values; other clauses are kept as they are.

    Args:
        clause: The clause.
        salt: The hash salt.

    Returns:
        The clause as a client snapshot carries it.
    """
    op = clause["op"]
    if op not in HASHED_OPS:
        return clause
    hashed: HashedClauseConfig = {
        **clause,
        "values": _digests(salt, clause["values"], distinct=op == "in"),
        "hashed": True,
    }
    return hashed


def _client_clauses(clauses: Iterable[ClauseConfig], salt: str) -> list[ClauseConfig]:
    """Hash a rule's clauses.

    Args:
        clauses: The clauses.
        salt: The hash salt.

    Returns:
        Copies hashed where they can be.
    """
    return [_client_clause(clause, salt) for clause in clauses]


def _client_flag(config: FlagConfig, salt: str) -> FlagConfig:
    """Hash a client-side flag's targets and ``eq`` and ``in`` clause values.

    Args:
        config: The flag config.
        salt: The hash salt.

    Returns:
        The flag as a client snapshot carries it.
    """
    targets: list[TargetConfig] = []
    for target in config.get("targets", []):
        hashed: HashedTargetConfig = {**target, "values": _digests_of_keys(salt, target["values"]), "hashed": True}
        targets.append(hashed)
    rules: list[RuleConfig] = [
        {**rule, "clauses": _client_clauses(rule["clauses"], salt)} for rule in config.get("rules", [])
    ]
    return {**config, "targets": targets, "rules": rules}


def _client_segment(segment: SegmentConfig, salt: str) -> SegmentConfig:
    """Strip a segment down to what a client key may read: no member lists, hashed values.

    Args:
        segment: The segment config.
        salt: The hash salt.

    Returns:
        A copy without ``included`` and ``excluded``, whose ``eq`` and ``in`` values are hashed.
    """
    stripped: SegmentConfig = {"key": segment.get("key", "")}
    if "context_kind" in segment:
        stripped["context_kind"] = segment["context_kind"]
    if "rules" in segment:
        rules: list[SegmentRuleConfig] = [
            {**rule, "clauses": _client_clauses(rule["clauses"], salt)} for rule in segment["rules"]
        ]
        stripped["rules"] = rules
    return stripped


def _referenced_segments(clauses: Iterable[ClauseConfig]) -> set[str]:
    """Collect the segment keys a list of clauses matches against.

    Args:
        clauses: The clauses.

    Returns:
        The keys of every ``segment_match`` clause's segments.
    """
    return {
        value
        for clause in clauses
        if clause["op"] == _SEGMENT_MATCH
        for value in clause["values"]
        if isinstance(value, str)
    }


def _reachable_segments(flags: Iterable[FlagConfig], segments: dict[str, SegmentConfig]) -> set[str]:
    """Find every segment the flags reference, directly or through other segments' rules.

    Args:
        flags: The flags.
        segments: Every segment, keyed by segment key.

    Returns:
        The keys of the reachable segments that exist.
    """
    pending = _referenced_segments(
        clause for flag in flags for rule in flag.get("rules", []) for clause in rule["clauses"]
    )
    reached: set[str] = set()
    while pending:
        key = pending.pop()
        segment = segments.get(key)
        if key in reached or segment is None:
            continue
        reached.add(key)
        pending |= _referenced_segments(clause for rule in segment.get("rules", []) for clause in rule["clauses"])
    return reached


def environment_snapshot(  # noqa: PLR0913
    project_key: str,
    environment_key: str,
    flags: Iterable[tuple[Flag, FlagEnvironment]],
    variant: SnapshotVariant,
    segments: Iterable[SegmentConfig] = (),
    *,
    hash_salt: str | None = None,
) -> ConfigSnapshot:
    """Assemble an environment's config snapshot for a server or a client key.

    The config version is the sum of every flag's definition and configuration versions,
    archived flags included. Every change increments one of them and nothing is ever deleted,
    so the sum grows with every change without a counter that every write would contend on.

    Args:
        project_key: The project.
        environment_key: The environment.
        flags: Every flag of the project, archived ones included, with its configuration here.
        variant: ``server`` for every live flag at schema version 1; ``client`` for live
            client-side flags only at schema version 2, with only the segments they reach,
            no segment member lists, and hashed targets and ``eq`` and ``in`` values.
        segments: The environment's segment configs.
        hash_salt: The client snapshot's hash salt, from `client_hash_salt`; required for a
            client snapshot and unused for a server one.

    Returns:
        The snapshot.

    Raises:
        ValueError: A client snapshot was asked for without a hash salt.
    """
    version = 0
    configs: dict[str, FlagConfig] = {}
    for flag, configuration in flags:
        version += flag.version + configuration.version
        if flag.archived or (variant == "client" and not flag.client_side):
            continue
        configs[flag.key] = flag_config(flag, configuration)
    keyed = {segment.get("key", ""): segment for segment in segments}
    if variant == "server":
        return {
            "schema_version": SCHEMA_VERSION,
            "version": version,
            "project": project_key,
            "environment": environment_key,
            "flags": dict(sorted(configs.items())),
            "segments": keyed,
        }
    if not hash_salt:
        message = "a client snapshot needs a hash salt"
        raise ValueError(message)
    reachable = _reachable_segments(configs.values(), keyed)
    return {
        "schema_version": CLIENT_SCHEMA_VERSION,
        "hash_salt": hash_salt,
        "version": version,
        "project": project_key,
        "environment": environment_key,
        "flags": {key: _client_flag(config, hash_salt) for key, config in sorted(configs.items())},
        "segments": {key: _client_segment(segment, hash_salt) for key, segment in keyed.items() if key in reachable},
    }


def encode_snapshot(snapshot: ConfigSnapshot) -> EncodedSnapshot:
    """Serialize a snapshot canonically and address it by its content.

    Equal snapshots always encode to equal bytes, so the digest names the content: an
    unchanged config keeps its ETag and its S3 object key.

    Args:
        snapshot: The snapshot.

    Returns:
        The canonical bytes and their SHA-256.
    """
    body = json.dumps(snapshot, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    return EncodedSnapshot(body=body, digest=hashlib.sha256(body).hexdigest())
