"""Pure, dependency-free flag evaluation shared by the Flagvane API and SDKs."""

from flagvane.evaluation.bucketing import BUCKET_COUNT, bucket
from flagvane.evaluation.engine import evaluate
from flagvane.evaluation.result import ErrorCode, EvaluationResult, Reason
from flagvane.evaluation.types import (
    ClauseConfig,
    ContextPartConfig,
    EvaluationContext,
    FlagConfig,
    JSONValue,
    MultiContextConfig,
    Operator,
    PrerequisiteConfig,
    RolloutConfig,
    RuleConfig,
    SegmentConfig,
    SegmentRuleConfig,
    ServeConfig,
    SingleContextConfig,
    TargetConfig,
    WeightedVariation,
)

__all__ = [
    "BUCKET_COUNT",
    "ClauseConfig",
    "ContextPartConfig",
    "ErrorCode",
    "EvaluationContext",
    "EvaluationResult",
    "FlagConfig",
    "JSONValue",
    "MultiContextConfig",
    "Operator",
    "PrerequisiteConfig",
    "Reason",
    "RolloutConfig",
    "RuleConfig",
    "SegmentConfig",
    "SegmentRuleConfig",
    "ServeConfig",
    "SingleContextConfig",
    "TargetConfig",
    "WeightedVariation",
    "bucket",
    "evaluate",
]
