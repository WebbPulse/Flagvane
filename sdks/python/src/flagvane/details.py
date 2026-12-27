"""The result of a typed flag evaluation and the SDK's error codes."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Generic, Literal, TypeAlias, TypeVar

from flagvane.evaluation.result import ErrorCode as EngineErrorCode
from flagvane.evaluation.result import Reason

T = TypeVar("T")

ClientErrorCode = Literal["PROVIDER_NOT_READY", "FLAG_NOT_FOUND", "TYPE_MISMATCH"]

ErrorCode: TypeAlias = EngineErrorCode | ClientErrorCode

__all__ = ["ClientErrorCode", "ErrorCode", "EvaluationDetails", "Reason"]


@dataclass(frozen=True)
class EvaluationDetails(Generic[T]):
    """A typed flag value with how it was decided.

    Attributes:
        flag_key: The evaluated flag's key.
        value: The served value, or the caller's default when nothing usable was served.
        variation_index: The served variation's index, or ``None`` when the default was returned.
        reason: The OpenFeature resolution reason.
        rule_id: The id of the matching rule, when a rule decided the result.
        error_code: Why the default was returned, set only when ``reason`` is ``ERROR``.
        error_message: What to fix, when the error code alone does not say, as for a refused ``matches`` pattern.
    """

    flag_key: str
    value: T
    variation_index: int | None
    reason: Reason
    rule_id: str | None = None
    error_code: ErrorCode | None = None
    error_message: str | None = None
