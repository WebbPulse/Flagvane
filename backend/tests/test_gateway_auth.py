"""Tests that management routes refuse requests no JWT authorizer verified.

The HTTP API's ``$default`` route reaches the same function without an authorizer, so the
application itself has to refuse ``/v1/orgs`` requests that carry no authorizer claims.
"""

import json
import time
from http import HTTPStatus

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from webbpulse.identity import (
    DeviceGrantRecord,
    DeviceGrantStores,
    InMemoryDeviceCodeStore,
    InMemoryDeviceGrantStore,
)

from app.main import create_app
from tests.conftest import OWNER, Tenancy

API_HOST = "abc123.execute-api.us-west-2.amazonaws.com"


def _request_context(authorizer: dict[str, object] | None) -> str:
    """Render the request context the Lambda Web Adapter forwards from an HTTP API event.

    Args:
        authorizer: The ``authorizer`` section, or ``None`` for a route with no authorizer.

    Returns:
        The ``x-amzn-request-context`` header value.
    """
    context: dict[str, object] = {"domainName": API_HOST, "routeKey": "$default", "stage": "$default"}
    if authorizer is not None:
        context["authorizer"] = authorizer
    return json.dumps(context)


@pytest.fixture
def client(application: FastAPI) -> TestClient:
    """A client for the application with no claims override, as deployed.

    Args:
        application: The application under test.

    Returns:
        A client whose requests carry only the headers each test sets.
    """
    return TestClient(application)


def test_management_route_without_request_context_is_unauthorized(client: TestClient, tenancy: Tenancy) -> None:
    """A management request carrying no request context at all is refused with 401."""
    org_id = tenancy.create_org("acme")

    response = client.get(f"/v1/orgs/{org_id}/projects")

    assert response.status_code == HTTPStatus.UNAUTHORIZED


def test_management_route_through_default_route_is_unauthorized(client: TestClient, tenancy: Tenancy) -> None:
    """A management request routed through ``$default``, with no authorizer section, is refused with 401."""
    org_id = tenancy.create_org("acme")

    response = client.get(
        f"/v1/orgs/{org_id}/projects",
        headers={"x-amzn-request-context": _request_context(None), "authorization": "Bearer forged"},
    )

    assert response.status_code == HTTPStatus.UNAUTHORIZED


def test_management_route_with_jwt_authorizer_claims_is_served(client: TestClient, tenancy: Tenancy) -> None:
    """A management request carrying the JWT authorizer's claims for a member is served."""
    org_id = tenancy.create_org("acme")
    authorizer: dict[str, object] = {
        "jwt": {"claims": {"sub": OWNER, "exp": str(int(time.time()) + 300)}, "scopes": None}
    }

    response = client.get(
        f"/v1/orgs/{org_id}/projects",
        headers={"x-amzn-request-context": _request_context(authorizer)},
    )

    assert response.status_code == HTTPStatus.OK


@pytest.mark.parametrize(
    ("method", "suffix"),
    [
        pytest.param("GET", "", id="summary"),
        pytest.param("POST", "/checkout-session", id="checkout"),
        pytest.param("POST", "/portal-session", id="portal"),
    ],
)
def test_billing_routes_through_default_route_are_unauthorized(
    client: TestClient, tenancy: Tenancy, method: str, suffix: str
) -> None:
    """An org billing request routed through ``$default``, with no authorizer section, is refused with 401."""
    org_id = tenancy.create_org("acme")

    response = client.request(
        method,
        f"/v1/orgs/{org_id}/billing{suffix}",
        json={"lookup_key": "flag_pro_monthly"} if suffix == "/checkout-session" else None,
        headers={"x-amzn-request-context": _request_context(None), "authorization": "Bearer forged"},
    )

    assert response.status_code == HTTPStatus.UNAUTHORIZED


def test_billing_summary_with_jwt_authorizer_claims_is_served(client: TestClient, tenancy: Tenancy) -> None:
    """An org billing request carrying the JWT authorizer's claims for the owner is served."""
    org_id = tenancy.create_org("acme")
    authorizer: dict[str, object] = {
        "jwt": {"claims": {"sub": OWNER, "exp": str(int(time.time()) + 300)}, "scopes": None}
    }

    response = client.get(
        f"/v1/orgs/{org_id}/billing",
        headers={"x-amzn-request-context": _request_context(authorizer)},
    )

    assert response.status_code == HTTPStatus.OK


DEVICE_GRANT_ID = "grant-1"


def _device_authorizer(user_id: str = OWNER, grant_id: str = DEVICE_GRANT_ID) -> dict[str, object]:
    """Render the JWT authorizer section for a ``flagvane login`` access token.

    Args:
        user_id: The subject the token names.
        grant_id: The device grant the token's ``sid`` names.

    Returns:
        The ``authorizer`` section of the request context.
    """
    claims = {
        "sub": user_id,
        "exp": str(int(time.time()) + 300),
        "aud": "https://testserver/api/auth/device",
        "grant": "device",
        "client_id": "flagvane-cli",
        "sid": grant_id,
    }
    return {"jwt": {"claims": claims, "scopes": None}}


def _device_grants(*, user_id: str = OWNER, revoked: bool = False, expires_in: int = 3600) -> DeviceGrantStores:
    """Build in-memory device grant stores holding one grant.

    Args:
        user_id: The person the grant belongs to.
        revoked: Whether the grant has been revoked.
        expires_in: Seconds from now until the grant's session cap.

    Returns:
        The stores.
    """
    grants = InMemoryDeviceGrantStore()
    grants.put(
        DeviceGrantRecord(
            grant_id=DEVICE_GRANT_ID,
            user_id=user_id,
            client_id="flagvane-cli",
            scopes=("data:read", "data:write"),
            created_at="2026-12-10T00:00:00Z",
            expires_at=int(time.time()) + expires_in,
            refresh_hash="hash",
            revoked=revoked,
        )
    )
    return DeviceGrantStores(codes=InMemoryDeviceCodeStore(), grants=grants)


def _device_client(tenancy: Tenancy, stores: DeviceGrantStores | None) -> TestClient:
    """Build a client for the application as deployed, with or without device login.

    Args:
        tenancy: The test tables and stores.
        stores: The device grant stores, or ``None`` for device login off.

    Returns:
        The client.
    """
    application = create_app(
        store=tenancy.store, directory=tenancy.directory, sdk_keys=tenancy.sdk_keys, device_grant_stores=stores
    )
    return TestClient(application)


def test_device_token_is_refused_while_device_login_is_off(tenancy: Tenancy) -> None:
    """A device token reaching an API with no device grant check fails closed with 401."""
    org_id = tenancy.create_org("acme")
    client = _device_client(tenancy, None)

    response = client.get(
        f"/v1/orgs/{org_id}/projects",
        headers={"x-amzn-request-context": _request_context(_device_authorizer())},
    )

    assert response.status_code == HTTPStatus.UNAUTHORIZED


def test_device_token_with_a_live_grant_is_served_on_org_routes(tenancy: Tenancy) -> None:
    """A ``flagvane login`` token whose grant is live reaches the member's org routes."""
    org_id = tenancy.create_org("acme")
    client = _device_client(tenancy, _device_grants())

    response = client.get(
        f"/v1/orgs/{org_id}/projects",
        headers={"x-amzn-request-context": _request_context(_device_authorizer())},
    )

    assert response.status_code == HTTPStatus.OK


def test_device_token_with_a_live_grant_is_served_on_me_routes(tenancy: Tenancy) -> None:
    """A ``flagvane login`` token whose grant is live lists the caller's orgs."""
    tenancy.create_org("acme")
    client = _device_client(tenancy, _device_grants())

    response = client.get("/me/orgs", headers={"x-amzn-request-context": _request_context(_device_authorizer())})

    assert response.status_code == HTTPStatus.OK


@pytest.mark.parametrize(
    "stores",
    [
        pytest.param(_device_grants(revoked=True), id="revoked"),
        pytest.param(_device_grants(expires_in=-60), id="expired"),
        pytest.param(_device_grants(user_id="someone-else"), id="another-users-grant"),
    ],
)
def test_device_token_without_a_live_grant_is_refused(tenancy: Tenancy, stores: DeviceGrantStores) -> None:
    """A device token whose grant is revoked, past its cap or someone else's is refused with 401."""
    org_id = tenancy.create_org("acme")
    client = _device_client(tenancy, stores)

    response = client.get(
        f"/v1/orgs/{org_id}/projects",
        headers={"x-amzn-request-context": _request_context(_device_authorizer())},
    )

    assert response.status_code == HTTPStatus.UNAUTHORIZED


def test_device_token_naming_an_unknown_grant_is_refused(tenancy: Tenancy) -> None:
    """A device token whose ``sid`` names no grant is refused with 401."""
    org_id = tenancy.create_org("acme")
    client = _device_client(tenancy, _device_grants())

    response = client.get(
        f"/v1/orgs/{org_id}/projects",
        headers={"x-amzn-request-context": _request_context(_device_authorizer(grant_id="grant-unknown"))},
    )

    assert response.status_code == HTTPStatus.UNAUTHORIZED


def test_browser_token_is_still_served_with_device_login_on(tenancy: Tenancy) -> None:
    """Turning device login on leaves a console session's token working as before."""
    org_id = tenancy.create_org("acme")
    client = _device_client(tenancy, _device_grants())
    authorizer: dict[str, object] = {
        "jwt": {"claims": {"sub": OWNER, "exp": str(int(time.time()) + 300)}, "scopes": None}
    }

    response = client.get(
        f"/v1/orgs/{org_id}/projects", headers={"x-amzn-request-context": _request_context(authorizer)}
    )

    assert response.status_code == HTTPStatus.OK
