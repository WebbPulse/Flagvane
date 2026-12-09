"""State and evaluation shared by the sync and asyncio clients."""

from __future__ import annotations

import logging
import math
import threading
from typing import TYPE_CHECKING, Final, TypeVar

from flagvane._version import __version__
from flagvane.details import EvaluationDetails
from flagvane.evaluation.engine import evaluate
from flagvane.snapshot import Snapshot, SnapshotError, parse_snapshot
from flagvane.transport import HttpRequest, HttpResponse

if TYPE_CHECKING:
    from collections.abc import Callable
    from typing import TypeGuard

    from flagvane.evaluation.types import EvaluationContext, JSONValue

T = TypeVar("T")

LOGGER: Final = logging.getLogger("flagvane")
CONFIG_PATH: Final = "/v1/config"
DEFAULT_POLL_INTERVAL: Final = 60.0
DEFAULT_REQUEST_TIMEOUT: Final = 10.0
HTTP_OK: Final = 200
HTTP_NOT_MODIFIED: Final = 304
AUTH_FAILURES: Final = frozenset({401, 403})


def validate_settings(sdk_key: str, base_url: str, poll_interval: float, request_timeout: float) -> None:
    """Reject settings a client cannot work with.

    Args:
        sdk_key: The environment's SDK key.
        base_url: The config service's base URL.
        poll_interval: Seconds between the end of one poll and the start of the next.
        request_timeout: Seconds to wait for each request.

    Raises:
        ValueError: When a setting is empty, not an http(s) URL, or not a positive finite number.
    """
    if not sdk_key.strip():
        message = "sdk_key must not be empty"
        raise ValueError(message)
    if not base_url.startswith(("https://", "http://")):
        message = "base_url must be an http:// or https:// URL"
        raise ValueError(message)
    for name, value in (("poll_interval", poll_interval), ("request_timeout", request_timeout)):
        if not math.isfinite(value) or value <= 0:
            message = f"{name} must be a positive number of seconds"
            raise ValueError(message)


class ConfigState:
    """The latest snapshot, its ETag and the connection health, safe to share across threads."""

    def __init__(self, *, sdk_key: str, base_url: str, request_timeout: float, logger: logging.Logger) -> None:
        """Create the state with no snapshot loaded.

        Args:
            sdk_key: The environment's SDK key, sent as a bearer token.
            base_url: The config service's base URL.
            request_timeout: Seconds to wait for each request.
            logger: Where connection problems are reported.
        """
        self._url = base_url.rstrip("/") + CONFIG_PATH
        self._sdk_key = sdk_key
        self._request_timeout = request_timeout
        self._logger = logger
        self._lock = threading.Lock()
        self._snapshot: Snapshot | None = None
        self._etag: str | None = None
        self._offline_reported = False

    @property
    def snapshot(self) -> Snapshot | None:
        """The latest snapshot, or ``None`` until one has loaded."""
        with self._lock:
            return self._snapshot

    def request(self) -> HttpRequest:
        """Build the next poll request, conditional on the held snapshot's ETag.

        Returns:
            The request.
        """
        headers = {
            "Authorization": f"Bearer {self._sdk_key}",
            "Accept": "application/json",
            "User-Agent": f"flagvane-python/{__version__}",
        }
        with self._lock:
            if self._etag is not None:
                headers["If-None-Match"] = self._etag
        return HttpRequest(url=self._url, headers=headers, timeout=self._request_timeout)

    def record_response(self, response: HttpResponse) -> None:
        """Apply a poll response: store a new snapshot, keep the current one on 304, or note the failure.

        Args:
            response: The response to the request from ``request``.
        """
        if response.status == HTTP_NOT_MODIFIED:
            self._recovered()
            return
        if response.status in AUTH_FAILURES:
            self._offline(f"the SDK key was rejected (HTTP {response.status})")
            return
        if response.status != HTTP_OK:
            self._offline(f"the config service answered HTTP {response.status}")
            return
        try:
            snapshot = parse_snapshot(response.body)
        except SnapshotError as error:
            self._offline(f"the config snapshot is invalid: {error}")
            return
        with self._lock:
            self._snapshot = snapshot
            self._etag = response.headers.get("etag")
        self._recovered()

    def record_failure(self, error: BaseException) -> None:
        """Note a poll that received no response.

        Args:
            error: Why the poll failed.
        """
        self._offline(f"the config service is unreachable: {error}")

    def _offline(self, cause: str) -> None:
        """Log the first failure of an outage at warning level and later ones at debug level.

        Args:
            cause: What went wrong.
        """
        with self._lock:
            first = not self._offline_reported
            self._offline_reported = True
            serving = "defaults" if self._snapshot is None else f"config version {self._snapshot.version}"
        if first:
            self._logger.warning("Flagvane is offline because %s; serving %s until it recovers", cause, serving)
        else:
            self._logger.debug("Flagvane is still offline because %s", cause)

    def _recovered(self) -> None:
        """Log the end of an outage, once."""
        with self._lock:
            was_offline = self._offline_reported
            self._offline_reported = False
        if was_offline:
            self._logger.info("Flagvane is back online")


def _is_bool(value: JSONValue) -> TypeGuard[bool]:
    """Check for a boolean.

    Args:
        value: The served value.

    Returns:
        Whether it is a boolean.
    """
    return isinstance(value, bool)


def _is_string(value: JSONValue) -> TypeGuard[str]:
    """Check for a string.

    Args:
        value: The served value.

    Returns:
        Whether it is a string.
    """
    return isinstance(value, str)


def _is_number(value: JSONValue) -> TypeGuard[float]:
    """Check for a number, excluding booleans.

    Args:
        value: The served value.

    Returns:
        Whether it is an int or float.
    """
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_json(_value: JSONValue) -> TypeGuard[JSONValue]:
    """Accept any JSON value.

    Args:
        _value: The served value.

    Returns:
        Always ``True``.
    """
    return True


class Evaluator:
    """Typed, local flag evaluation against the latest snapshot; never raises and never blocks on I/O."""

    _state: ConfigState

    @property
    def ready(self) -> bool:
        """Whether a snapshot has loaded, so evaluations use real config rather than defaults."""
        return self._state.snapshot is not None

    @property
    def config_version(self) -> int | None:
        """The loaded snapshot's version, or ``None`` until one has loaded."""
        snapshot = self._state.snapshot
        return None if snapshot is None else snapshot.version

    def bool_value(self, flag_key: str, default: bool, context: EvaluationContext | None = None) -> bool:  # noqa: FBT001
        """Evaluate a boolean flag.

        Args:
            flag_key: The flag key.
            default: Returned when the flag cannot be evaluated or does not serve a boolean.
            context: The evaluation context; defaults to an anonymous user.

        Returns:
            The served value or the default.
        """
        return self.bool_details(flag_key, default, context).value

    def bool_details(
        self,
        flag_key: str,
        default: bool,  # noqa: FBT001
        context: EvaluationContext | None = None,
    ) -> EvaluationDetails[bool]:
        """Evaluate a boolean flag, with how the value was decided.

        Args:
            flag_key: The flag key.
            default: Returned when the flag cannot be evaluated or does not serve a boolean.
            context: The evaluation context; defaults to an anonymous user.

        Returns:
            The value with its variation index, reason, rule id and error code.
        """
        return self._details(flag_key, default, context, _is_bool)

    def string_value(self, flag_key: str, default: str, context: EvaluationContext | None = None) -> str:
        """Evaluate a string flag.

        Args:
            flag_key: The flag key.
            default: Returned when the flag cannot be evaluated or does not serve a string.
            context: The evaluation context; defaults to an anonymous user.

        Returns:
            The served value or the default.
        """
        return self.string_details(flag_key, default, context).value

    def string_details(
        self, flag_key: str, default: str, context: EvaluationContext | None = None
    ) -> EvaluationDetails[str]:
        """Evaluate a string flag, with how the value was decided.

        Args:
            flag_key: The flag key.
            default: Returned when the flag cannot be evaluated or does not serve a string.
            context: The evaluation context; defaults to an anonymous user.

        Returns:
            The value with its variation index, reason, rule id and error code.
        """
        return self._details(flag_key, default, context, _is_string)

    def number_value(self, flag_key: str, default: float, context: EvaluationContext | None = None) -> float:
        """Evaluate a number flag.

        Args:
            flag_key: The flag key.
            default: Returned when the flag cannot be evaluated or does not serve a number.
            context: The evaluation context; defaults to an anonymous user.

        Returns:
            The served value, an ``int`` or ``float`` as published, or the default.
        """
        return self.number_details(flag_key, default, context).value

    def number_details(
        self, flag_key: str, default: float, context: EvaluationContext | None = None
    ) -> EvaluationDetails[float]:
        """Evaluate a number flag, with how the value was decided.

        Args:
            flag_key: The flag key.
            default: Returned when the flag cannot be evaluated or does not serve a number.
            context: The evaluation context; defaults to an anonymous user.

        Returns:
            The value with its variation index, reason, rule id and error code.
        """
        return self._details(flag_key, default, context, _is_number)

    def json_value(self, flag_key: str, default: JSONValue, context: EvaluationContext | None = None) -> JSONValue:
        """Evaluate a JSON flag.

        Args:
            flag_key: The flag key.
            default: Returned when the flag cannot be evaluated.
            context: The evaluation context; defaults to an anonymous user.

        Returns:
            The served value or the default.
        """
        return self.json_details(flag_key, default, context).value

    def json_details(
        self, flag_key: str, default: JSONValue, context: EvaluationContext | None = None
    ) -> EvaluationDetails[JSONValue]:
        """Evaluate a JSON flag, with how the value was decided.

        Args:
            flag_key: The flag key.
            default: Returned when the flag cannot be evaluated.
            context: The evaluation context; defaults to an anonymous user.

        Returns:
            The value with its variation index, reason, rule id and error code.
        """
        return self._details(flag_key, default, context, _is_json)

    def _details(
        self,
        flag_key: str,
        default: T,
        context: EvaluationContext | None,
        accept: Callable[[JSONValue], TypeGuard[T]],
    ) -> EvaluationDetails[T]:
        """Evaluate a flag and keep its value only if it has the requested type.

        Args:
            flag_key: The flag key.
            default: Returned when the flag cannot be evaluated or serves no value of the type.
            context: The evaluation context; defaults to an anonymous user.
            accept: Whether a served value has the requested type.

        Returns:
            The value with its variation index, reason, rule id and error code.
        """
        snapshot = self._state.snapshot
        if snapshot is None:
            return EvaluationDetails(flag_key, default, None, "ERROR", error_code="PROVIDER_NOT_READY")
        flag = snapshot.flags.get(flag_key)
        if flag is None:
            return EvaluationDetails(flag_key, default, None, "ERROR", error_code="FLAG_NOT_FOUND")
        result = evaluate(flag, {} if context is None else context, snapshot.segments, snapshot.flags)
        if result.reason == "ERROR":
            return EvaluationDetails(flag_key, default, None, "ERROR", error_code=result.error_code)
        if result.variation_index is None:
            return EvaluationDetails(flag_key, default, None, result.reason, rule_id=result.rule_id)
        value = result.value
        if not accept(value):
            return EvaluationDetails(flag_key, default, None, "ERROR", error_code="TYPE_MISMATCH")
        return EvaluationDetails(flag_key, value, result.variation_index, result.reason, rule_id=result.rule_id)
