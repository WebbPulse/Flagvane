"""Failures the CLI and the MCP server report: always the API's own message, plus a hint on what to do next."""

from collections.abc import Mapping
from http import HTTPStatus
from typing import Final

from pydantic import JsonValue

HINTS_BY_CODE: Final[Mapping[str, str]] = {
    "version_conflict": "Someone changed it since it was read. Run the command again to work from the latest version.",
    "already_exists": "Pick another key, or read the existing one with `flagvane flags get`.",
    "archived": "Restore the project, environment or flag first, or work on a live one.",
    "invalid_cursor": "Start again without --cursor; a cursor is only valid for the list that returned it.",
    "slug_unavailable": "Pick another slug.",
}
"""The hint for an API error code whose fix does not depend on the status alone."""

HINTS_BY_STATUS: Final[Mapping[int, str]] = {
    HTTPStatus.BAD_REQUEST: "Check the arguments against `flagvane --help`.",
    HTTPStatus.UNAUTHORIZED: "Sign in with `flagvane login`, or set FLAGVANE_TOKEN to a current access token.",
    HTTPStatus.FORBIDDEN: "Your role in this org does not allow it. Ask an org admin for the editor role.",
    HTTPStatus.NOT_FOUND: (
        "Check the org, project, environment and flag keys with `flagvane orgs list`, "
        "`flagvane projects list` and `flagvane flags list`."
    ),
    HTTPStatus.CONFLICT: "Re-read the resource and try again.",
    HTTPStatus.UNPROCESSABLE_CONTENT: "Fix the fields named above and try again.",
    HTTPStatus.TOO_MANY_REQUESTS: "Wait a moment and try again.",
}
"""The hint for an API error status when its code has no hint of its own."""

SERVER_ERROR_HINT: Final = "Flagvane could not answer. Try again shortly; quote the request id if it keeps failing."
"""The hint for any 5xx answer."""

FALLBACK_HINT: Final = "Check the request and try again."
"""The hint for a status with nothing more specific to say."""


class FlagvaneError(Exception):
    """A failure to show a person or an agent: what went wrong and what to do about it.

    Attributes:
        message: What went wrong, in the API's words where the API answered.
        hint: What to do next.
    """

    def __init__(self, message: str, hint: str) -> None:
        """Hold the message and the hint.

        Args:
            message: What went wrong.
            hint: What to do next.
        """
        super().__init__(message)
        self.message = message
        self.hint = hint

    def __str__(self) -> str:
        """The message, then the hint on its own line.

        Returns:
            The rendered failure.
        """
        return f"{self.message}\nHint: {self.hint}"


class ApiError(FlagvaneError):
    """An error answer from the Flagvane API.

    Attributes:
        status: The HTTP status.
        error_code: The API's ``error_code``, or ``None`` when the body carried none.
        request_id: The API's ``request_id``, or ``None`` when the body carried none.
    """

    def __init__(
        self,
        message: str,
        hint: str,
        *,
        status: int,
        error_code: str | None = None,
        request_id: str | None = None,
    ) -> None:
        """Hold the API's answer.

        Args:
            message: The API's message, with any field problems appended.
            hint: What to do next.
            status: The HTTP status.
            error_code: The API's ``error_code``.
            request_id: The API's ``request_id``.
        """
        super().__init__(message, hint)
        self.status = status
        self.error_code = error_code
        self.request_id = request_id


def hint_for(status: int, error_code: str | None) -> str:
    """The hint for an API error.

    Args:
        status: The HTTP status.
        error_code: The API's ``error_code``, if any.

    Returns:
        The code's hint, else the status's, else the generic one.
    """
    if error_code is not None and error_code in HINTS_BY_CODE:
        return HINTS_BY_CODE[error_code]
    if status >= HTTPStatus.INTERNAL_SERVER_ERROR:
        return SERVER_ERROR_HINT
    return HINTS_BY_STATUS.get(status, FALLBACK_HINT)


def _text(body: Mapping[str, JsonValue], name: str) -> str | None:
    """A string field of the error body.

    Args:
        body: The error body.
        name: The field.

    Returns:
        The field's value when it is a non-empty string, else ``None``.
    """
    value = body.get(name)
    return value if isinstance(value, str) and value else None


def _field_problems(body: Mapping[str, JsonValue]) -> list[str]:
    """Each field problem of a validation error, as ``field: message``.

    Args:
        body: The error body.

    Returns:
        The problems, empty when the body lists none.
    """
    details = body.get("details")
    if not isinstance(details, list):
        return []
    problems: list[str] = []
    for detail in details:
        if not isinstance(detail, dict):
            continue
        field = detail.get("field")
        message = detail.get("message")
        if isinstance(message, str):
            problems.append(f"{field}: {message}" if isinstance(field, str) and field else message)
    return problems


def api_error(status: int, body: JsonValue) -> ApiError:
    """Build the error for an API answer, keeping the API's message.

    Args:
        status: The HTTP status.
        body: The decoded response body, or ``None`` when it was not JSON.

    Returns:
        The error, carrying the API's message, field problems, code and request id.
    """
    fields: Mapping[str, JsonValue] = body if isinstance(body, dict) else {}
    message = _text(fields, "message") or _text(fields, "detail") or f"The API answered {status}."
    problems = _field_problems(fields)
    if problems:
        message = "\n".join([message, *(f"  - {problem}" for problem in problems)])
    error_code = _text(fields, "error_code")
    request_id = _text(fields, "request_id")
    if request_id is not None:
        message = f"{message}\nRequest id: {request_id}"
    return ApiError(message, hint_for(status, error_code), status=status, error_code=error_code, request_id=request_id)
