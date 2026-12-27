"""An org's members: list, change a role, remove, leave, the last-owner guard and the tenant boundary."""

import asyncio
from collections.abc import Callable
from http import HTTPStatus
from typing import Final

import pytest
from fastapi.testclient import TestClient
from webbpulse.tenancy.core import OrgId, OrgRole

from tests.conftest import OUTSIDER, OWNER, Tenancy

ADMIN: Final = "user-admin"
MEMBER: Final = "user-member"
VIEWER: Final = "user-viewer"
BILLING: Final = "user-billing"
SECOND_OWNER: Final = "user-second-owner"
OTHER_OWNER: Final = "user-other-owner"
SEEDED: Final[tuple[tuple[str, OrgRole], ...]] = (
    (ADMIN, "admin"),
    (MEMBER, "member"),
    (VIEWER, "viewer"),
    (BILLING, "billing"),
)
"""The members the org fixture adds beside its owner, oldest first."""

type ClientFor = Callable[[str], TestClient]


@pytest.fixture
def org(tenancy: Tenancy) -> OrgId:
    """An org with an owner, an admin, a member, a viewer and a billing member.

    Args:
        tenancy: The test tables and stores.

    Returns:
        The org's id.
    """
    org_id = tenancy.create_org("acme")
    for user_id, role in SEEDED:
        tenancy.add_member(org_id, user_id, role)
    return org_id


def roles(tenancy: Tenancy, org_id: OrgId) -> dict[str, OrgRole]:
    """Read every member's role from the directory.

    Args:
        tenancy: The test tables and stores.
        org_id: The org.

    Returns:
        Each member's role, by user id.
    """
    return {member.user_id: member.role for member in asyncio.run(tenancy.directory.list_members(org_id))}


@pytest.mark.parametrize("caller", [OWNER, ADMIN, MEMBER, VIEWER, BILLING])
def test_every_member_lists_the_members_with_their_roles(org: OrgId, client_for: ClientFor, caller: str) -> None:
    """Every role reads the list, oldest membership first, with each member's role and join time."""
    response = client_for(caller).get(f"/v1/orgs/{org}/members")

    assert response.status_code == HTTPStatus.OK
    body = response.json()
    assert [(member["user_id"], member["role"]) for member in body] == [
        (OWNER, "owner"),
        (ADMIN, "admin"),
        (MEMBER, "member"),
        (VIEWER, "viewer"),
        (BILLING, "billing"),
    ]
    assert all(set(member) == {"user_id", "role", "created_at"} for member in body)


@pytest.mark.parametrize("caller", [OWNER, ADMIN])
def test_an_owner_or_admin_changes_a_members_role(
    tenancy: Tenancy, org: OrgId, client_for: ClientFor, caller: str
) -> None:
    """The answer carries the new role and the directory agrees."""
    response = client_for(caller).patch(f"/v1/orgs/{org}/members/{MEMBER}", json={"role": "viewer"})

    assert response.status_code == HTTPStatus.OK
    assert response.json()["role"] == "viewer"
    assert response.json()["user_id"] == MEMBER
    assert roles(tenancy, org)[MEMBER] == "viewer"


@pytest.mark.parametrize("caller", [MEMBER, VIEWER, BILLING])
def test_a_role_without_members_manage_cannot_change_roles(
    tenancy: Tenancy, org: OrgId, client_for: ClientFor, caller: str
) -> None:
    """Members, viewers and billing members are refused with 403 and nothing changes."""
    response = client_for(caller).patch(f"/v1/orgs/{org}/members/{VIEWER}", json={"role": "admin"})

    assert response.status_code == HTTPStatus.FORBIDDEN
    assert roles(tenancy, org)[VIEWER] == "viewer"


def test_an_owner_promotes_a_member_to_owner(tenancy: Tenancy, org: OrgId, client_for: ClientFor) -> None:
    """Only an owner grants the owner role."""
    response = client_for(OWNER).patch(f"/v1/orgs/{org}/members/{ADMIN}", json={"role": "owner"})

    assert response.status_code == HTTPStatus.OK
    assert roles(tenancy, org)[ADMIN] == "owner"


@pytest.mark.parametrize("target", [ADMIN, MEMBER])
def test_an_admin_cannot_grant_the_owner_role(tenancy: Tenancy, org: OrgId, client_for: ClientFor, target: str) -> None:
    """An admin promoting themselves or anyone else to owner is refused."""
    before = roles(tenancy, org)

    response = client_for(ADMIN).patch(f"/v1/orgs/{org}/members/{target}", json={"role": "owner"})

    assert response.status_code == HTTPStatus.FORBIDDEN
    assert roles(tenancy, org) == before


def test_an_admin_cannot_change_or_remove_an_owner(tenancy: Tenancy, org: OrgId, client_for: ClientFor) -> None:
    """An owner is out of an admin's reach, even with a second owner in the org."""
    tenancy.add_member(org, SECOND_OWNER, "owner")
    admin = client_for(ADMIN)

    demoted = admin.patch(f"/v1/orgs/{org}/members/{OWNER}", json={"role": "member"})
    removed = admin.delete(f"/v1/orgs/{org}/members/{SECOND_OWNER}")

    assert demoted.status_code == HTTPStatus.FORBIDDEN
    assert removed.status_code == HTTPStatus.FORBIDDEN
    assert roles(tenancy, org)[OWNER] == "owner"
    assert roles(tenancy, org)[SECOND_OWNER] == "owner"


def test_the_last_owner_cannot_be_demoted(tenancy: Tenancy, org: OrgId, client_for: ClientFor) -> None:
    """Demoting the only owner, themselves included, answers 409 ``last_owner``."""
    response = client_for(OWNER).patch(f"/v1/orgs/{org}/members/{OWNER}", json={"role": "admin"})

    assert response.status_code == HTTPStatus.CONFLICT
    assert response.json()["error_code"] == "last_owner"
    assert roles(tenancy, org)[OWNER] == "owner"


def test_an_owner_is_demoted_while_another_remains(tenancy: Tenancy, org: OrgId, client_for: ClientFor) -> None:
    """With a second owner, the first may step down."""
    tenancy.add_member(org, SECOND_OWNER, "owner")

    response = client_for(OWNER).patch(f"/v1/orgs/{org}/members/{OWNER}", json={"role": "admin"})

    assert response.status_code == HTTPStatus.OK
    assert roles(tenancy, org)[OWNER] == "admin"


def test_setting_the_same_role_answers_the_member_unchanged(
    tenancy: Tenancy, org: OrgId, client_for: ClientFor
) -> None:
    """A no-op change answers 200 with the member as stored, the sole owner included."""
    response = client_for(OWNER).patch(f"/v1/orgs/{org}/members/{OWNER}", json={"role": "owner"})

    assert response.status_code == HTTPStatus.OK
    assert response.json()["role"] == "owner"
    assert roles(tenancy, org)[OWNER] == "owner"


@pytest.mark.parametrize(
    "body",
    [
        pytest.param({"role": "superuser"}, id="unknown-role"),
        pytest.param({}, id="missing-role"),
        pytest.param({"role": "member", "user_id": OWNER}, id="extra-field"),
    ],
)
def test_a_malformed_role_change_is_refused(
    tenancy: Tenancy, org: OrgId, client_for: ClientFor, body: dict[str, object]
) -> None:
    """A role outside the shared role set, or any other field, answers 422."""
    response = client_for(OWNER).patch(f"/v1/orgs/{org}/members/{MEMBER}", json=body)

    assert response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    assert roles(tenancy, org)[MEMBER] == "member"


@pytest.mark.parametrize("caller", [OWNER, ADMIN])
def test_an_owner_or_admin_removes_a_member(tenancy: Tenancy, org: OrgId, client_for: ClientFor, caller: str) -> None:
    """The member leaves the list and the removed user loses the org at once."""
    response = client_for(caller).delete(f"/v1/orgs/{org}/members/{MEMBER}")

    assert response.status_code == HTTPStatus.NO_CONTENT
    assert MEMBER not in roles(tenancy, org)
    removed = client_for(MEMBER)
    assert removed.get(f"/v1/orgs/{org}/members").status_code == HTTPStatus.NOT_FOUND
    assert removed.get("/me/orgs").json() == []


@pytest.mark.parametrize("caller", [MEMBER, VIEWER, BILLING])
def test_a_role_without_members_manage_cannot_remove(
    tenancy: Tenancy, org: OrgId, client_for: ClientFor, caller: str
) -> None:
    """Removal by a member, viewer or billing member answers 403 and removes no one."""
    response = client_for(caller).delete(f"/v1/orgs/{org}/members/{ADMIN}")

    assert response.status_code == HTTPStatus.FORBIDDEN
    assert ADMIN in roles(tenancy, org)


def test_the_last_owner_cannot_be_removed(tenancy: Tenancy, org: OrgId, client_for: ClientFor) -> None:
    """Removing the only owner answers 409 ``last_owner``."""
    response = client_for(OWNER).delete(f"/v1/orgs/{org}/members/{OWNER}")

    assert response.status_code == HTTPStatus.CONFLICT
    assert response.json()["error_code"] == "last_owner"
    assert roles(tenancy, org)[OWNER] == "owner"


@pytest.mark.parametrize("caller", [ADMIN, MEMBER, VIEWER, BILLING])
def test_a_member_leaves_the_org(tenancy: Tenancy, org: OrgId, client_for: ClientFor, caller: str) -> None:
    """Any non-owner leaves, and the org is gone from their list."""
    client = client_for(caller)

    response = client.delete(f"/v1/orgs/{org}/membership")

    assert response.status_code == HTTPStatus.NO_CONTENT
    assert caller not in roles(tenancy, org)
    assert client.get("/me/orgs").json() == []


def test_the_last_owner_cannot_leave(tenancy: Tenancy, org: OrgId, client_for: ClientFor) -> None:
    """The only owner leaving answers 409 ``last_owner``; with a second owner they may go."""
    owner = client_for(OWNER)

    refused = owner.delete(f"/v1/orgs/{org}/membership")
    tenancy.add_member(org, SECOND_OWNER, "owner")
    left = owner.delete(f"/v1/orgs/{org}/membership")

    assert refused.status_code == HTTPStatus.CONFLICT
    assert refused.json()["error_code"] == "last_owner"
    assert left.status_code == HTTPStatus.NO_CONTENT
    assert roles(tenancy, org) == {
        ADMIN: "admin",
        MEMBER: "member",
        VIEWER: "viewer",
        BILLING: "billing",
        SECOND_OWNER: "owner",
    }


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        pytest.param("GET", "/members", None, id="list"),
        pytest.param("PATCH", f"/members/{OWNER}", {"role": "member"}, id="change"),
        pytest.param("DELETE", f"/members/{OWNER}", None, id="remove"),
        pytest.param("DELETE", "/membership", None, id="leave"),
    ],
)
def test_a_member_of_another_org_is_refused(  # noqa: PLR0913, PLR0917
    tenancy: Tenancy,
    org: OrgId,
    client_for: ClientFor,
    method: str,
    path: str,
    body: dict[str, object] | None,
) -> None:
    """The owner of another org, and a user in no org, get 404 on this org's members and change nothing."""
    tenancy.create_org("globex", owner=OTHER_OWNER)
    before = roles(tenancy, org)

    for caller in (OTHER_OWNER, OUTSIDER):
        response = client_for(caller).request(method, f"/v1/orgs/{org}{path}", json=body)
        assert response.status_code == HTTPStatus.NOT_FOUND

    assert roles(tenancy, org) == before


def test_a_member_of_another_org_cannot_be_targeted(tenancy: Tenancy, org: OrgId, client_for: ClientFor) -> None:
    """Changing or removing a user who belongs only to another org answers 404 and leaves both orgs alone."""
    other = tenancy.create_org("globex", owner=OTHER_OWNER)
    owner = client_for(OWNER)

    changed = owner.patch(f"/v1/orgs/{org}/members/{OTHER_OWNER}", json={"role": "member"})
    removed = owner.delete(f"/v1/orgs/{org}/members/{OTHER_OWNER}")

    assert changed.status_code == HTTPStatus.NOT_FOUND
    assert removed.status_code == HTTPStatus.NOT_FOUND
    assert OTHER_OWNER not in roles(tenancy, org)
    assert roles(tenancy, other) == {OTHER_OWNER: "owner"}
