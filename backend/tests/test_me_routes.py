"""``GET /me/orgs``: the signed-in user's orgs in the shared tenancy shape."""

from collections.abc import Callable
from http import HTTPStatus

from fastapi import FastAPI
from fastapi.testclient import TestClient

from tests.conftest import OUTSIDER, OWNER, Tenancy

MEMBER = "user-member"


def test_the_list_holds_every_org_the_caller_belongs_to(
    tenancy: Tenancy, client_for: Callable[[str], TestClient]
) -> None:
    """Each org appears once, in creation order, with the caller's role and the snake case shape."""
    first = tenancy.create_org("acme")
    second = tenancy.create_org("globex")

    response = client_for(OWNER).get("/me/orgs")

    assert response.status_code == HTTPStatus.OK
    assert response.json() == [
        {"org_id": first, "slug": "acme", "name": "Acme", "status": "pending", "role": "owner"},
        {"org_id": second, "slug": "globex", "name": "Globex", "status": "pending", "role": "owner"},
    ]


def test_a_member_sees_their_own_role(tenancy: Tenancy, client_for: Callable[[str], TestClient]) -> None:
    """The role is the caller's, not the owner's."""
    org = tenancy.create_org("acme")
    tenancy.add_member(org, MEMBER, "viewer")

    body = client_for(MEMBER).get("/me/orgs").json()

    assert [(entry["org_id"], entry["role"]) for entry in body] == [(org, "viewer")]


def test_a_user_in_no_org_gets_an_empty_list(tenancy: Tenancy, client_for: Callable[[str], TestClient]) -> None:
    """Another user's orgs never appear."""
    tenancy.create_org("acme")

    response = client_for(OUTSIDER).get("/me/orgs")

    assert response.status_code == HTTPStatus.OK
    assert response.json() == []


def test_a_caller_with_no_session_is_refused(application: FastAPI) -> None:
    """With no authorizer claims the list answers 401."""
    with TestClient(application) as client:
        assert client.get("/me/orgs").status_code == HTTPStatus.UNAUTHORIZED
