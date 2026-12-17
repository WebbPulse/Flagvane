"""``POST /v1/orgs``: a signed-in user creates an org and becomes its owner."""

import asyncio
from collections.abc import Callable
from http import HTTPStatus

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from webbpulse.tenancy.core import parse_org_id

from tests.conftest import OUTSIDER, OWNER, Tenancy


def test_the_caller_creates_an_org_and_owns_it(tenancy: Tenancy, client_for: Callable[[str], TestClient]) -> None:
    """The answer is the new org's summary with the owner role, and the directory agrees."""
    response = client_for(OWNER).post("/v1/orgs", json={"name": "  Acme Inc  ", "slug": "acme"})

    assert response.status_code == HTTPStatus.CREATED
    body = response.json()
    org_id = parse_org_id(body["org_id"])
    assert body == {"org_id": org_id, "slug": "acme", "name": "Acme Inc", "status": "pending", "role": "owner"}
    membership = asyncio.run(tenancy.directory.get_membership(org_id, OWNER))
    assert membership is not None
    assert membership.role == "owner"
    assert [member.user_id for member in asyncio.run(tenancy.directory.list_members(org_id))] == [OWNER]


def test_the_new_org_is_listed_for_its_creator_only(client_for: Callable[[str], TestClient]) -> None:
    """``GET /me/orgs`` shows the new org to its creator and to no one else."""
    created = client_for(OWNER).post("/v1/orgs", json={"name": "Acme", "slug": "acme"}).json()

    assert client_for(OWNER).get("/me/orgs").json() == [created]
    assert client_for(OUTSIDER).get("/me/orgs").json() == []


def test_the_creator_can_use_the_new_org(client_for: Callable[[str], TestClient]) -> None:
    """The owner role opens the org's management routes at once."""
    owner = client_for(OWNER)
    org_id = owner.post("/v1/orgs", json={"name": "Acme", "slug": "acme"}).json()["org_id"]

    response = owner.post(f"/v1/orgs/{org_id}/projects", json={"key": "web", "name": "Web"})

    assert response.status_code == HTTPStatus.CREATED


def test_a_taken_slug_is_refused(tenancy: Tenancy, client_for: Callable[[str], TestClient]) -> None:
    """A slug any org already holds answers 409, and the caller gains no org."""
    tenancy.create_org("acme")

    response = client_for(OUTSIDER).post("/v1/orgs", json={"name": "Other Acme", "slug": "acme"})

    assert response.status_code == HTTPStatus.CONFLICT
    assert response.json()["error_code"] == "slug_unavailable"
    assert client_for(OUTSIDER).get("/me/orgs").json() == []


@pytest.mark.parametrize(
    "body",
    [
        pytest.param({"name": "Acme", "slug": "Acme"}, id="uppercase-slug"),
        pytest.param({"name": "Acme", "slug": "ac"}, id="short-slug"),
        pytest.param({"name": "Acme", "slug": "-acme"}, id="leading-hyphen"),
        pytest.param({"name": "Acme", "slug": "a" * 41}, id="long-slug"),
        pytest.param({"name": "   ", "slug": "acme"}, id="blank-name"),
        pytest.param({"name": "x" * 201, "slug": "acme"}, id="long-name"),
        pytest.param({"slug": "acme"}, id="missing-name"),
        pytest.param({"name": "Acme"}, id="missing-slug"),
        pytest.param({"name": "Acme", "slug": "acme", "owner": "someone-else"}, id="extra-field"),
    ],
)
def test_a_malformed_body_is_refused(client_for: Callable[[str], TestClient], body: dict[str, object]) -> None:
    """A bad name or slug answers 422 and creates nothing."""
    response = client_for(OWNER).post("/v1/orgs", json=body)

    assert response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    assert client_for(OWNER).get("/me/orgs").json() == []


def test_a_caller_with_no_session_is_refused(application: FastAPI) -> None:
    """With no authorizer claims the create answers 401."""
    with TestClient(application) as client:
        response = client.post("/v1/orgs", json={"name": "Acme", "slug": "acme"})

    assert response.status_code == HTTPStatus.UNAUTHORIZED
