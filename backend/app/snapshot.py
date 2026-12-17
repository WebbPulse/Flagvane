"""Render stored flags as schema version 1 flag configs and whole-environment config snapshots.

`flag_config` produces the ``flag`` shape of ``spec/snapshot/schema.json``, exactly what the
evaluation engine in the SDKs consumes. `environment_snapshot` assembles a whole environment's
snapshot for a server or a client key, and `encode_snapshot` serializes it canonically with the
strong, content-addressed ETag the config endpoint and the published S3 objects carry.
"""

import hashlib
import json
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Final, Literal, TypedDict

from flagvane.evaluation.types import (
    ClauseConfig,
    FlagConfig,
    JSONValue,
    PrerequisiteConfig,
    RolloutConfig,
    RuleConfig,
    SegmentConfig,
    ServeConfig,
    TargetConfig,
    WeightedVariation,
)

from app.models import Clause, Flag, FlagEnvironment, Rollout, Rule, Serve, Target

SCHEMA_VERSION: Final = 1
"""The snapshot wire format's major version."""

type SnapshotVariant = Literal["server", "client"]
"""Which keys a snapshot is for: a client snapshot holds only what a client key may read."""

SNAPSHOT_VARIANTS: Final[tuple[SnapshotVariant, ...]] = ("server", "client")
"""Every snapshot variant, in publishing order."""


class ConfigSnapshot(TypedDict):
    """A whole environment's config, the document of ``spec/snapshot/schema.json``.

    Attributes:
        schema_version: The wire format's major version.
        version: The environment's config version; it grows with every flag change.
        project: The project key.
        environment: The environment key.
        flags: Flag configs keyed by flag key.
        segments: Segment configs keyed by segment key.
    """

    schema_version: Literal[1]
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


def _client_segment(segment: SegmentConfig) -> SegmentConfig:
    """Strip a segment down to what a client key may read: no included or excluded member lists.

    Args:
        segment: The segment config.

    Returns:
        A copy without ``included`` and ``excluded``.
    """
    stripped: SegmentConfig = {"key": segment.get("key", "")}
    if "context_kind" in segment:
        stripped["context_kind"] = segment["context_kind"]
    if "rules" in segment:
        stripped["rules"] = segment["rules"]
    return stripped


def environment_snapshot(
    project_key: str,
    environment_key: str,
    flags: Iterable[tuple[Flag, FlagEnvironment]],
    variant: SnapshotVariant,
    segments: Iterable[SegmentConfig] = (),
) -> ConfigSnapshot:
    """Assemble an environment's config snapshot for a server or a client key.

    The config version is the sum of every flag's definition and configuration versions,
    archived flags included. Every change increments one of them and nothing is ever deleted,
    so the sum grows with every change without a counter that every write would contend on.

    Args:
        project_key: The project.
        environment_key: The environment.
        flags: Every flag of the project, archived ones included, with its configuration here.
        variant: ``server`` for every live flag; ``client`` for live client-side flags only,
            with segment member lists stripped.
        segments: The environment's segment configs.

    Returns:
        The snapshot.
    """
    version = 0
    configs: dict[str, FlagConfig] = {}
    for flag, configuration in flags:
        version += flag.version + configuration.version
        if flag.archived or (variant == "client" and not flag.client_side):
            continue
        configs[flag.key] = flag_config(flag, configuration)
    rendered = (_client_segment(segment) if variant == "client" else segment for segment in segments)
    return {
        "schema_version": SCHEMA_VERSION,
        "version": version,
        "project": project_key,
        "environment": environment_key,
        "flags": dict(sorted(configs.items())),
        "segments": {segment.get("key", ""): segment for segment in rendered},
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
