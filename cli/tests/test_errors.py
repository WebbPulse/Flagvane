"""Tests for turning API error answers into errors that carry the API's message and a hint."""

from http import HTTPStatus

import pytest

from flagvane_cli.errors import FALLBACK_HINT, SERVER_ERROR_HINT, FlagvaneError, api_error, hint_for


def test_api_error_keeps_the_message_code_and_request_id() -> None:
    """The API's own message and request id reach the user, with a hint for its code."""
    error = api_error(
        HTTPStatus.CONFLICT,
        {"message": "Flag changed.", "error_code": "version_conflict", "request_id": "req-9", "status": 409},
    )

    assert error.status == HTTPStatus.CONFLICT
    assert error.error_code == "version_conflict"
    assert error.request_id == "req-9"
    assert error.message.startswith("Flag changed.")
    assert "Request id: req-9" in error.message
    assert "again" in error.hint


def test_api_error_lists_each_field_problem() -> None:
    """A validation answer names every field that was wrong."""
    error = api_error(
        422,
        {
            "message": "Invalid request.",
            "error_code": "VALIDATION_ERROR",
            "details": [{"field": "body.key", "message": "String should match pattern", "type": "string_pattern"}],
        },
    )

    assert "  - body.key: String should match pattern" in error.message


def test_api_error_falls_back_to_detail_then_status() -> None:
    """A body with only ``detail``, or no JSON at all, still yields a message."""
    assert api_error(400, {"detail": "Bad cursor."}).message == "Bad cursor."
    assert api_error(502, None).message == "The API answered 502."


@pytest.mark.parametrize(
    ("status", "error_code", "expected"),
    [
        (401, None, "flagvane login"),
        (404, "not_found", "list"),
        (503, None, SERVER_ERROR_HINT),
        (418, None, FALLBACK_HINT),
    ],
)
def test_hint_for_status_and_code(status: int, error_code: str | None, expected: str) -> None:
    """Every status gets a hint, the code's when there is one, else the status's."""
    assert expected in hint_for(status, error_code)


def test_str_shows_message_and_hint() -> None:
    """Printing an error shows the hint under the message."""
    assert str(FlagvaneError("Broken.", "Fix it.")) == "Broken.\nHint: Fix it."
