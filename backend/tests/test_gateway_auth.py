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
