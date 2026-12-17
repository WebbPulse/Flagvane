"""Tests for the management evaluation route a signed-in org member calls."""

from collections.abc import Callable
from http import HTTPStatus

import pytest
from fastapi.testclient import TestClient
from webbpulse.tenancy.core import OrgId

from tests.conftest import OUTSIDER, OWNER, Tenancy
from tests.test_api import BOOLEAN_FLAG


@pytest.fixture
def org(tenancy: Tenancy) -> OrgId:
    """An org owned by `OWNER`.

    Args:
        tenancy: The test tables and stores.

    Returns:
        The org's id.
    """
    return tenancy.create_org("acme")


@pytest.fixture
def project(client_for: Callable[[str], TestClient], org: OrgId) -> str:
    """Create project ``web`` with environment ``production`` and flag ``new-checkout``.

    Args:
        client_for: Builds authenticated clients.
        org: The org.

    Returns:
        The project's path.
    """
    owner = client_for(OWNER)
    base = f"/v1/orgs/{org}"
    path = f"{base}/projects/web"
    assert owner.post(f"{base}/projects", json={"key": "web", "name": "Web"}).status_code == HTTPStatus.CREATED
    created = owner.post(f"{path}/environments", json={"key": "production", "name": "Production"})
    assert created.status_code == HTTPStatus.CREATED
    assert owner.post(f"{path}/flags", json=BOOLEAN_FLAG).status_code == HTTPStatus.CREATED
    return path


def _turn_on(owner: TestClient, project: str) -> None:
    """Turn ``new-checkout`` on in production, serving the true variation to everyone.

    Args:
        owner: A client authenticated as the org owner.
        project: The project's path.
    """
    response = owner.put(
        f"{project}/flags/new-checkout/environments/production",
        json={"version": 0, "on": True, "targeting": {"fallthrough": {"variation": 0}}},
    )
    assert response.status_code == HTTPStatus.OK


def test_a_member_evaluates_a_flag(client_for: Callable[[str], TestClient], project: str) -> None:
    """An org member reads what a flag serves in an environment without an SDK key."""
    owner = client_for(OWNER)
    _turn_on(owner, project)

    response = owner.post(
        f"{project}/environments/production/evaluate",
        json={"flag_key": "new-checkout", "context": {"targetingKey": "user-1"}},
    )

    assert response.status_code == HTTPStatus.OK
    body = response.json()
    assert body["value"] is True
    assert body["variation_index"] == 0
    assert body["reason"] == "STATIC"
    assert body["flag_version"] == 1


def test_a_flag_never_configured_serves_its_off_variation(
    client_for: Callable[[str], TestClient], project: str
) -> None:
    """A flag with no saved configuration evaluates off at configuration version 0."""
    response = client_for(OWNER).post(
        f"{project}/environments/production/evaluate",
        json={"flag_key": "new-checkout", "context": {"targetingKey": "user-1"}},
    )

    assert response.status_code == HTTPStatus.OK
    body = response.json()
    assert body["value"] is False
    assert body["flag_version"] == 0


@pytest.mark.parametrize(
    ("environment", "flag"),
    [("missing", "new-checkout"), ("production", "missing")],
)
def test_unknown_environments_and_flags_are_not_found(
    client_for: Callable[[str], TestClient], project: str, environment: str, flag: str
) -> None:
    """An unknown environment or flag is a 404."""
    response = client_for(OWNER).post(
        f"{project}/environments/{environment}/evaluate",
        json={"flag_key": flag, "context": {"targetingKey": "user-1"}},
    )

    assert response.status_code == HTTPStatus.NOT_FOUND


def test_an_outsider_cannot_evaluate(client_for: Callable[[str], TestClient], project: str) -> None:
    """Someone outside the org gets the same 404 as for an org that does not exist."""
    response = client_for(OUTSIDER).post(
        f"{project}/environments/production/evaluate",
        json={"flag_key": "new-checkout", "context": {"targetingKey": "user-1"}},
    )

    assert response.status_code == HTTPStatus.NOT_FOUND


def test_unknown_body_fields_are_refused(client_for: Callable[[str], TestClient], project: str) -> None:
    """The request body is validated like the SDK route's."""
    response = client_for(OWNER).post(
        f"{project}/environments/production/evaluate",
        json={"flag_key": "new-checkout", "context": {}, "extra": 1},
    )

    assert response.status_code == HTTPStatus.UNPROCESSABLE_CONTENT
