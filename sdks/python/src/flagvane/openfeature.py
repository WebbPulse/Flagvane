"""An OpenFeature provider backed by ``FlagvaneClient``; needs the ``flagvane[openfeature]`` extra.

The base ``flagvane`` package never imports this module, so installing it pulls in nothing.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import TYPE_CHECKING, Final, TypeVar

try:
    from openfeature.exception import ErrorCode as OpenFeatureErrorCode
    from openfeature.flag_evaluation import FlagResolutionDetails, Reason
    from openfeature.provider import AbstractProvider, Metadata
except ImportError as error:
    message = "the Flagvane OpenFeature provider needs the openfeature extra: pip install 'flagvane[openfeature]'"
    raise ImportError(message) from error

if TYPE_CHECKING:
    from openfeature.evaluation_context import EvaluationContext, EvaluationContextAttribute
    from openfeature.flag_evaluation import FlagValueType

    from flagvane.client import FlagvaneClient
    from flagvane.details import ErrorCode, EvaluationDetails
    from flagvane.evaluation.types import (
        ContextPartConfig,
        JSONValue,
        MultiContextConfig,
        SingleContextConfig,
    )
    from flagvane.evaluation.types import (
        EvaluationContext as FlagvaneContext,
    )

T = TypeVar("T")
U = TypeVar("U")

PROVIDER_NAME: Final = "Flagvane"
KIND_ATTRIBUTE: Final = "kind"
MULTI_KIND: Final = "multi"
TARGETING_KEY: Final = "targetingKey"
DEFAULT_READY_TIMEOUT: Final = 10.0

_ERROR_CODES: Final[Mapping[ErrorCode, OpenFeatureErrorCode]] = {
    "PROVIDER_NOT_READY": OpenFeatureErrorCode.PROVIDER_NOT_READY,
    "FLAG_NOT_FOUND": OpenFeatureErrorCode.FLAG_NOT_FOUND,
    "TYPE_MISMATCH": OpenFeatureErrorCode.TYPE_MISMATCH,
    "INVALID_CONTEXT": OpenFeatureErrorCode.INVALID_CONTEXT,
    "MALFORMED_FLAG": OpenFeatureErrorCode.PARSE_ERROR,
    "MALFORMED_SEGMENT": OpenFeatureErrorCode.PARSE_ERROR,
}

FlagObject = Sequence["FlagValueType"] | Mapping[str, "FlagValueType"]


def _json(value: EvaluationContextAttribute) -> JSONValue:
    """Convert an OpenFeature context attribute to JSON, writing datetimes as ISO 8601.

    Args:
        value: The attribute value.

    Returns:
        The JSON value.
    """
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, Mapping):
        return {str(name): _json(item) for name, item in value.items()}
    if isinstance(value, (bool, int, float, str)):
        return value
    return [_json(item) for item in value]


def _part(value: Mapping[str, EvaluationContextAttribute]) -> ContextPartConfig:
    """Convert one kind's attribute mapping of a multi-kind context.

    Args:
        value: The kind's attributes, with its targeting key under ``targetingKey``.

    Returns:
        The context part.
    """
    part: ContextPartConfig = {
        "attributes": {str(name): _json(item) for name, item in value.items() if name != TARGETING_KEY}
    }
    targeting_key = value.get(TARGETING_KEY)
    if isinstance(targeting_key, str):
        part["targetingKey"] = targeting_key
    return part


def to_flagvane_context(context: EvaluationContext | None) -> FlagvaneContext:
    """Convert an OpenFeature evaluation context to a Flagvane context.

    The ``kind`` attribute names the context kind and defaults to ``user``. With
    ``kind`` set to ``multi``, every attribute whose value is a mapping becomes one kind's part,
    whose ``targetingKey`` member is that part's targeting key.

    Args:
        context: The OpenFeature context.

    Returns:
        The Flagvane context.
    """
    if context is None:
        return {}
    kind = context.attributes.get(KIND_ATTRIBUTE)
    if kind == MULTI_KIND:
        multi: MultiContextConfig = {
            "kind": "multi",
            "contexts": {
                str(name): _part(value) for name, value in context.attributes.items() if isinstance(value, Mapping)
            },
        }
        return multi
    single: SingleContextConfig = {
        "attributes": {str(name): _json(value) for name, value in context.attributes.items() if name != KIND_ATTRIBUTE},
    }
    if isinstance(kind, str):
        single["kind"] = kind
    if context.targeting_key is not None:
        single["targetingKey"] = context.targeting_key
    return single


def _flag_value(value: JSONValue) -> FlagValueType | None:
    """Convert a JSON value to an OpenFeature value, which cannot carry null.

    Args:
        value: The JSON value.

    Returns:
        The converted value, or ``None`` when the value is or contains null.
    """
    if value is None:
        return None
    if isinstance(value, list):
        items = [_flag_value(item) for item in value]
        present = [item for item in items if item is not None]
        return present if len(present) == len(items) else None
    if isinstance(value, dict):
        members = {name: _flag_value(item) for name, item in value.items()}
        kept = {name: item for name, item in members.items() if item is not None}
        return kept if len(kept) == len(members) else None
    return value


def _resolution(details: EvaluationDetails[U], value: T) -> FlagResolutionDetails[T]:
    """Convert Flagvane evaluation details to an OpenFeature resolution of the given value.

    Args:
        details: The evaluation details.
        value: The value to resolve to, converted from ``details.value`` or the caller's default.

    Returns:
        The resolution, carrying the variation index as the variant and the rule id as metadata.
    """
    error_code = None
    if details.error_code is not None:
        error_code = _ERROR_CODES.get(details.error_code, OpenFeatureErrorCode.GENERAL)
    return FlagResolutionDetails(
        value=value,
        error_code=error_code,
        error_message=details.error_message or details.error_code,
        reason=Reason(details.reason),
        variant=None if details.variation_index is None else str(details.variation_index),
        flag_metadata={} if details.rule_id is None else {"rule_id": details.rule_id},
    )


def _mismatch(default: T) -> FlagResolutionDetails[T]:
    """Build the resolution for a served value of the wrong type.

    Args:
        default: The caller's default.

    Returns:
        The default with a ``TYPE_MISMATCH`` error.
    """
    return FlagResolutionDetails(
        value=default,
        error_code=OpenFeatureErrorCode.TYPE_MISMATCH,
        error_message="TYPE_MISMATCH",
        reason=Reason.ERROR,
    )


class FlagvaneProvider(AbstractProvider):
    """Resolves OpenFeature flags locally through a ``FlagvaneClient``.

    The provider owns the client's lifecycle: ``initialize`` waits for its first poll and
    ``shutdown`` closes it. Evaluation never blocks, so OpenFeature's async resolvers reuse the
    sync ones. Object flags whose value contains a JSON null resolve to the default with
    ``TYPE_MISMATCH``, because OpenFeature's object type has no null.
    """

    def __init__(self, client: FlagvaneClient, *, ready_timeout: float = DEFAULT_READY_TIMEOUT) -> None:
        """Create the provider.

        Args:
            client: The client to resolve flags through.
            ready_timeout: The most seconds ``initialize`` waits for the first poll.
        """
        super().__init__()
        self._client = client
        self._ready_timeout = ready_timeout

    def initialize(self, evaluation_context: EvaluationContext) -> None:  # noqa: ARG002
        """Wait for the client's first poll; when offline, flags resolve to defaults until it recovers.

        Args:
            evaluation_context: The global context, unused because evaluation takes it per call.
        """
        self._client.wait_until_ready(self._ready_timeout)

    def shutdown(self) -> None:
        """Close the client."""
        self._client.close()

    def get_metadata(self) -> Metadata:
        """Describe the provider.

        Returns:
            The provider's name.
        """
        return Metadata(name=PROVIDER_NAME)

    def resolve_boolean_details(
        self,
        flag_key: str,
        default_value: bool,  # noqa: FBT001
        evaluation_context: EvaluationContext | None = None,
    ) -> FlagResolutionDetails[bool]:
        """Resolve a boolean flag.

        Args:
            flag_key: The flag key.
            default_value: Returned when the flag cannot be evaluated or is not boolean.
            evaluation_context: The merged OpenFeature context.

        Returns:
            The resolution.
        """
        details = self._client.bool_details(flag_key, default_value, to_flagvane_context(evaluation_context))
        return _resolution(details, details.value)

    def resolve_string_details(
        self,
        flag_key: str,
        default_value: str,
        evaluation_context: EvaluationContext | None = None,
    ) -> FlagResolutionDetails[str]:
        """Resolve a string flag.

        Args:
            flag_key: The flag key.
            default_value: Returned when the flag cannot be evaluated or is not a string.
            evaluation_context: The merged OpenFeature context.

        Returns:
            The resolution.
        """
        details = self._client.string_details(flag_key, default_value, to_flagvane_context(evaluation_context))
        return _resolution(details, details.value)

    def resolve_integer_details(
        self,
        flag_key: str,
        default_value: int,
        evaluation_context: EvaluationContext | None = None,
    ) -> FlagResolutionDetails[int]:
        """Resolve an integer flag.

        Args:
            flag_key: The flag key.
            default_value: Returned when the flag cannot be evaluated or is not an integer.
            evaluation_context: The merged OpenFeature context.

        Returns:
            The resolution.
        """
        details = self._client.number_details(flag_key, default_value, to_flagvane_context(evaluation_context))
        value = details.value
        if isinstance(value, int):
            return _resolution(details, value)
        return _mismatch(default_value)

    def resolve_float_details(
        self,
        flag_key: str,
        default_value: float,
        evaluation_context: EvaluationContext | None = None,
    ) -> FlagResolutionDetails[float]:
        """Resolve a float flag; integer values are converted.

        Args:
            flag_key: The flag key.
            default_value: Returned when the flag cannot be evaluated or is not a number.
            evaluation_context: The merged OpenFeature context.

        Returns:
            The resolution.
        """
        details = self._client.number_details(flag_key, default_value, to_flagvane_context(evaluation_context))
        return _resolution(details, float(details.value))

    def resolve_object_details(
        self,
        flag_key: str,
        default_value: FlagObject,
        evaluation_context: EvaluationContext | None = None,
    ) -> FlagResolutionDetails[FlagObject]:
        """Resolve an object flag: a JSON array or object.

        Args:
            flag_key: The flag key.
            default_value: Returned when the flag cannot be evaluated or is not a null-free array or object.
            evaluation_context: The merged OpenFeature context.

        Returns:
            The resolution.
        """
        details = self._client.json_details(flag_key, None, to_flagvane_context(evaluation_context))
        if details.variation_index is None:
            return _resolution(details, default_value)
        value = _flag_value(details.value)
        if isinstance(value, (list, dict)):
            return _resolution(details, value)
        return _mismatch(default_value)
