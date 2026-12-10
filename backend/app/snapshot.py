"""Render a stored flag and its environment configuration as a schema version 1 flag config.

The output is the ``flag`` shape of ``spec/snapshot/schema.json``, exactly what the evaluation
engine in the SDKs consumes, so the config endpoint can serve it unchanged.
"""

from flagvane.evaluation.types import (
    ClauseConfig,
    FlagConfig,
    JSONValue,
    PrerequisiteConfig,
    RolloutConfig,
    RuleConfig,
    ServeConfig,
    TargetConfig,
    WeightedVariation,
)

from app.models import Clause, Flag, FlagEnvironment, Rollout, Rule, Serve, Target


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
