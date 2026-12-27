"""The evaluation result, its OpenFeature reasons and the engine's error codes."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, NoReturn

if TYPE_CHECKING:
    from flagvane.evaluation.types import JSONValue

Reason = Literal["STATIC", "TARGETING_MATCH", "SPLIT", "DISABLED", "DEFAULT", "ERROR"]

ErrorCode = Literal[
    "MALFORMED_FLAG",
    "MALFORMED_SEGMENT",
    "INVALID_CONTEXT",
    "BUCKET_BY_MISSING",
    "PREREQUISITE_CYCLE",
    "SEGMENT_CYCLE",
    "GENERAL",
]


@dataclass(frozen=True)
class EvaluationResult:
    """The outcome of evaluating one flag for one context.

    Attributes:
        value: The served variation's value, or ``None`` when no variation is served.
        variation_index: The served variation's index, or ``None`` when no variation is served.
        reason: The OpenFeature resolution reason.
        rule_id: The id of the matching rule, when a rule decided the result.
        error_code: Why evaluation failed, set only when ``reason`` is ``ERROR``.
        prerequisite_key: The first prerequisite that was not met, when one turned the flag off.
        error_message: What to fix, when the error code alone does not say, as for a refused ``matches`` pattern.
    """

    value: JSONValue
    variation_index: int | None
    reason: Reason
    rule_id: str | None = None
    error_code: ErrorCode | None = None
    prerequisite_key: str | None = None
    error_message: str | None = None


class EvaluationError(Exception):
    """Raised inside the engine to abandon an evaluation with an error code.

    It never escapes ``evaluate``, which turns it into an ``ERROR`` result.

    Attributes:
        code: The error code reported on the result.
        message: The error message reported on the result, if any.
    """

    def __init__(self, code: ErrorCode, message: str | None = None) -> None:
        """Create the error.

        Args:
            code: The error code reported on the result.
            message: The error message reported on the result, if any.
        """
        super().__init__(code)
        self.code: ErrorCode = code
        self.message = message


def fail(code: ErrorCode) -> NoReturn:
    """Abandon the evaluation.

    Args:
        code: The error code reported on the result.

    Raises:
        EvaluationError: Always.
    """
    raise EvaluationError(code)
