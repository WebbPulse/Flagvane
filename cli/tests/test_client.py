"""Tests for the management API client."""

from http import HTTPStatus

import httpx
import pytest

from flagvane_cli.client import FlagvaneApi
from flagvane_cli.errors import ApiError, FlagvaneError
from tests.fakes import BASE_URL, BEARER, ORG_ID, FakeFlagvane


def test_requests_carry_the_bearer_token_and_quote_path_segments() -> None:
    """Every request is authenticated, and keys are escaped in the path."""
    fake = FakeFlagvane()

    with pytest.raises(ApiError):
        fake.api().get_flag(ORG_ID, "web", "a/b")

    (request,) = fake.requests
    assert request.headers["Authorization"] == f"Bearer {BEARER}"
    assert request.url.raw_path.endswith(b"/flags/a%2Fb")


def test_error_answers_carry_the_message_and_hint() -> None:
    """A 404 answer becomes an error with the API's message and a hint."""
    with pytest.raises(ApiError) as caught:
        FakeFlagvane().api().get_flag(ORG_ID, "web", "missing")

    assert caught.value.status == HTTPStatus.NOT_FOUND
    assert "'missing' was not found" in caught.value.message
    assert "flagvane flags list" in caught.value.hint


def test_rejected_token_hints_at_login() -> None:
    """A 401 tells the user to sign in."""
    fake = FakeFlagvane()
    api = FlagvaneApi(BASE_URL, lambda: "stale", http=httpx.Client(transport=httpx.MockTransport(fake.handle)))

    with pytest.raises(ApiError) as caught:
        api.list_orgs()

    assert "flagvane login" in caught.value.hint


def test_unreachable_api_is_a_flagvane_error() -> None:
    """A network failure is reported with a hint to check the URL."""

    def refuse(request: httpx.Request) -> httpx.Response:
        """Fail like a refused connection.

        Args:
            request: The request.

        Raises:
            httpx.ConnectError: Always.
        """
        msg = "refused"
        raise httpx.ConnectError(msg, request=request)

    api = FlagvaneApi(BASE_URL, lambda: BEARER, http=httpx.Client(transport=httpx.MockTransport(refuse)))

    with pytest.raises(FlagvaneError) as caught:
        api.list_orgs()

    assert "FLAGVANE_API_URL" in caught.value.hint


def test_unexpected_shape_is_a_flagvane_error() -> None:
    """An answer the client cannot decode asks the user to upgrade."""
    api = FlagvaneApi(
        BASE_URL,
        lambda: BEARER,
        http=httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200, json={"items": 3}))),
    )

    with pytest.raises(FlagvaneError, match="does not understand"):
        api.list_flags(ORG_ID, "web")


def test_list_flags_sends_paging_and_archived_parameters() -> None:
    """List parameters reach the API only when set."""
    fake = FakeFlagvane()

    with fake.api() as api:
        api.list_flags(ORG_ID, "web", cursor="c1", limit=10, include_archived=True)
        api.list_flags(ORG_ID, "web")

    first, second = fake.requests
    assert dict(first.url.params) == {"limit": "10", "cursor": "c1", "include_archived": "true"}
    assert dict(second.url.params) == {"limit": "50"}
