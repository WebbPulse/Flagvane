"""Inviting people by email: send, list, resend, revoke, accept, the seat limit and the tenant boundary."""

import asyncio
import json
import logging
import re
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from typing import Final

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx2 import Response
from webbpulse.dynamodb import Repository
from webbpulse.email_cap import EmailSendCap
from webbpulse.identity import IdentitySettings
from webbpulse.identity.email import RecordingEmailSender
from webbpulse.tenancy.core import Membership, MembershipConflict, OrgId, OrgRole

from app.invite_email import INVITE_CAPS, InviteMailer
from app.invite_store import DynamoInviteStore
from app.invites import InviteService
from app.main import create_app
from app.routes import caller_claims
from tests.conftest import (
    IDENTITY_PREFIX,
    ISSUER,
    OUTSIDER,
    OWNER,
    RATE_LIMITS_TABLE,
    SIGNING_KEY,
    TEST_USER_HEADER,
    Tenancy,
    _test_claims,
)

ADMIN: Final = "user-admin"
MEMBER: Final = "user-member"
VIEWER: Final = "user-viewer"
BILLING: Final = "user-billing"
INVITEE: Final = "user-invitee"
OTHER_OWNER: Final = "user-other-owner"
INVITED: Final = "new.person@example.com"
CONSOLE: Final = "https://console.example.com"
ACCEPT: Final = "/me/invites/accept"
START: Final = datetime(2026, 12, 27, 12, tzinfo=UTC)
LINK: Final = re.compile(re.escape(CONSOLE) + r"/invites#(\S+)")


@dataclass
class World:
    """What a test controls around the application.

    Attributes:
        tenancy: The test tables and stores.
        application: The application under test.
        sender: Records the mail.
        emails: Each user's verified address.
        seats: The seat limit every org has, or ``None`` for no limit.
        now: The current time.
    """

    tenancy: Tenancy
    sender: RecordingEmailSender = field(default_factory=RecordingEmailSender)
    emails: dict[str, str | None] = field(default_factory=lambda: {INVITEE: INVITED})
    seats: int | None = None
    now: datetime = START
    application: FastAPI = field(init=False)

    def __post_init__(self) -> None:
        """Build the application over the test tables with this world's mail, seats, users and clock."""
        settings = IdentitySettings(
            environment="test",
            issuer=ISSUER,
            audience="flagvane-test-api",
            signing_key_arns=[SIGNING_KEY],
            product_name="Flagvane",
            frontend_base_url=CONSOLE,
        )
        cap = EmailSendCap(INVITE_CAPS, namespace="org_invite", logical_name=RATE_LIMITS_TABLE, prefix="")

        async def seat_limit(_org_id: OrgId) -> int | None:
            """Answer this world's seat limit for every org."""
            return self.seats

        service = InviteService(
            DynamoInviteStore(self.tenancy.flags),
            self.tenancy.directory,
            seat_limit=seat_limit,
            verified_email=self.emails.get,
            mail=InviteMailer(settings, lambda: self.sender, cap),
            clock=lambda: self.now,
        )
        self.application = create_app(
            store=self.tenancy.store,
            directory=self.tenancy.directory,
            sdk_keys=self.tenancy.sdk_keys,
            invites=service,
        )
        self.application.dependency_overrides[caller_claims] = _test_claims

    def request(self, user_id: str, method: str, path: str, body: object = None) -> Response:
        """Send a request as a user.

        Args:
            user_id: The user.
            method: The HTTP method.
            path: The path.
            body: The JSON body, or ``None`` for none.

        Returns:
            The response.
        """
        with TestClient(self.application, headers={TEST_USER_HEADER: user_id}) as client:
            return client.request(method, path, json=body)

    def invite(self, org_id: OrgId, *, by: str = OWNER, email: str = INVITED, role: OrgRole = "member") -> Response:
        """Invite an address to an org.

        Args:
            org_id: The org.
            by: The inviting user.
            email: The address.
            role: The role.

        Returns:
            The response.
        """
        return self.request(by, "POST", f"/v1/orgs/{org_id}/invites", {"email": email, "role": role})

    def accept(self, token: str, *, by: str = INVITEE) -> Response:
        """Accept an invite.

        Args:
            token: The token.
            by: The accepting user.

        Returns:
            The response.
        """
        return self.request(by, "POST", ACCEPT, {"token": token})

    def token(self, email: str = INVITED) -> str:
        """Read the token from the last invite mailed to an address.

        Args:
            email: The address.

        Returns:
            The token.
        """
        message = self.sender.last_for(email)
        assert message is not None
        found = LINK.search(message.text)
        assert found is not None
        return found.group(1)

    def role_of(self, org_id: OrgId, user_id: str) -> OrgRole | None:
        """Read a user's role in an org.

        Args:
            org_id: The org.
            user_id: The user.

        Returns:
            The role, or ``None`` for a non-member.
        """
        membership = asyncio.run(self.tenancy.directory.get_membership(org_id, user_id))
        return None if membership is None else membership.role


@pytest.fixture
def world(tenancy: Tenancy) -> Iterator[World]:
    """An application whose mail, seats, users and clock the test controls.

    Args:
        tenancy: The test tables and stores.

    Yields:
        The world.
    """
    built = World(tenancy)
    yield built
    built.application.dependency_overrides.clear()


@pytest.fixture
def org(tenancy: Tenancy) -> OrgId:
    """An org with an owner, an admin, a member, a viewer and a billing member.

    Args:
        tenancy: The test tables and stores.

    Returns:
        The org's id.
    """
    org_id = tenancy.create_org("acme")
    seeded: tuple[tuple[str, OrgRole], ...] = (
        (ADMIN, "admin"),
        (MEMBER, "member"),
        (VIEWER, "viewer"),
        (BILLING, "billing"),
    )
    for user_id, role in seeded:
        tenancy.add_member(org_id, user_id, role)
    return org_id


def assert_refused(response: Response, status: HTTPStatus, code: str) -> None:
    """Check a refusal's status and code.

    Args:
        response: The response.
        status: The expected status.
        code: The expected error code.
    """
    assert (response.status_code, response.json()["error_code"]) == (status, code)


@pytest.mark.parametrize("caller", [OWNER, ADMIN])
def test_an_invited_person_joins_with_the_offered_role(world: World, org: OrgId, caller: str) -> None:
    """An owner or admin invites; the mailed link adds the matching account with that role."""
    created = world.invite(org, by=caller, email="New.Person@Example.com", role="viewer")

    assert created.status_code == HTTPStatus.CREATED
    body = created.json()
    assert (body["email"], body["role"], body["invited_by"]) == (INVITED, "viewer", caller)
    assert body["email_sent"] is True
    accepted = world.accept(world.token())
    assert accepted.status_code == HTTPStatus.OK
    assert (accepted.json()["org_id"], accepted.json()["role"]) == (org, "viewer")
    assert world.role_of(org, INVITEE) == "viewer"
    assert world.request(OWNER, "GET", f"/v1/orgs/{org}/invites").json() == []


def test_the_mail_names_the_org_and_role_on_one_subject_line(world: World) -> None:
    """An org name with line breaks and markup cannot break the subject or inject HTML."""
    created = asyncio.run(
        world.tenancy.directory.create_org(slug="odd", name="Odd\r\nBcc: <b>x</b>", owner_user_id=OWNER)
    )

    world.invite(created.org_id, role="admin")

    message = world.sender.sent[-1]
    assert message.subject == "You are invited to join Odd Bcc: <b>x</b> on Flagvane"
    assert "with the role admin" in message.text
    assert "<b>x</b>" not in (message.html or "")


def test_pending_invites_are_listed_without_any_secret(world: World, org: OrgId) -> None:
    """The list is oldest first, marks expired invites, and carries no token or hash."""
    world.now = datetime.now(UTC) - timedelta(days=8)
    world.invite(org, email="first@example.com")
    world.now = datetime.now(UTC)
    world.invite(org, email="second@example.com")

    body = world.request(ADMIN, "GET", f"/v1/orgs/{org}/invites").json()

    assert [(each["email"], each["expired"]) for each in body] == [
        ("first@example.com", True),
        ("second@example.com", False),
    ]
    assert set(body[0]) == {"invite_id", "email", "role", "invited_by", "created_at", "expires_at", "expired"}


@pytest.mark.parametrize("caller", [MEMBER, VIEWER, BILLING])
def test_other_roles_cannot_touch_invites(world: World, org: OrgId, caller: str) -> None:
    """Every invite route needs the permission to manage members."""
    invite_id = world.invite(org).json()["invite_id"]
    base = f"/v1/orgs/{org}/invites"

    answers = [
        world.request(caller, "GET", base),
        world.invite(org, by=caller, email="x@example.com"),
        world.request(caller, "POST", f"{base}/{invite_id}/resend"),
        world.request(caller, "POST", f"{base}/{invite_id}/revoke"),
    ]

    assert {answer.status_code for answer in answers} == {HTTPStatus.FORBIDDEN}
    assert len(world.sender.sent) == 1


def test_only_an_owner_handles_an_owner_invite(world: World, org: OrgId) -> None:
    """An admin can neither send, resend nor revoke an invite to the owner role."""
    base = f"/v1/orgs/{org}/invites"
    assert world.invite(org, by=ADMIN, role="owner").status_code == HTTPStatus.FORBIDDEN
    invite_id = world.invite(org, role="owner").json()["invite_id"]

    for action in ("resend", "revoke"):
        assert world.request(ADMIN, "POST", f"{base}/{invite_id}/{action}").status_code == HTTPStatus.FORBIDDEN

    assert world.accept(world.token()).status_code == HTTPStatus.OK
    assert world.role_of(org, INVITEE) == "owner"


@pytest.mark.parametrize("email", ["", "no-at", "a@b", "a@b.com\n", "a b@example.com", "a@example.com,b@example.com"])
def test_a_malformed_address_is_refused(world: World, org: OrgId, email: str) -> None:
    """Nothing is stored or mailed for text that is not one address."""
    assert world.invite(org, email=email).status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    assert world.sender.sent == []


def test_an_address_has_one_pending_invite_until_it_expires(world: World, org: OrgId) -> None:
    """A second invite to an address is refused while the first is live, and replaces it once expired."""
    first = world.invite(org).json()["invite_id"]
    assert_refused(world.invite(org, email=INVITED.upper()), HTTPStatus.CONFLICT, "already_invited")

    world.now += timedelta(days=7)
    second = world.invite(org)

    assert second.status_code == HTTPStatus.CREATED
    listed = world.request(OWNER, "GET", f"/v1/orgs/{org}/invites").json()
    assert [each["invite_id"] for each in listed] == [second.json()["invite_id"]]
    assert second.json()["invite_id"] != first


def test_a_link_works_once(world: World, org: OrgId) -> None:
    """A used link admits nobody, even its own account after it was removed."""
    world.invite(org)
    token = world.token()
    assert world.accept(token).status_code == HTTPStatus.OK
    assert_refused(world.accept(token), HTTPStatus.CONFLICT, "already_member")

    asyncio.run(world.tenancy.directory.remove_member(org, INVITEE))

    assert_refused(world.accept(token), HTTPStatus.NOT_FOUND, "invite_not_found")
    assert world.role_of(org, INVITEE) is None


def test_an_expired_link_is_refused_until_it_is_resent(world: World, org: OrgId) -> None:
    """Expiry answers 410; resending renews the time and replaces the link."""
    invite_id = world.invite(org).json()["invite_id"]
    old = world.token()
    world.now += timedelta(days=7)
    assert_refused(world.accept(old), HTTPStatus.GONE, "invite_expired")

    resent = world.request(ADMIN, "POST", f"/v1/orgs/{org}/invites/{invite_id}/resend")

    assert resent.status_code == HTTPStatus.OK
    assert (resent.json()["email_sent"], resent.json()["invited_by"]) == (True, ADMIN)
    assert_refused(world.accept(old), HTTPStatus.NOT_FOUND, "invite_not_found")
    assert world.accept(world.token()).status_code == HTTPStatus.OK


def test_a_revoked_link_is_refused(world: World, org: OrgId) -> None:
    """Revoking kills the link and empties the list; revoking or resending again answers 404."""
    invite_id = world.invite(org).json()["invite_id"]
    path = f"/v1/orgs/{org}/invites/{invite_id}"

    assert world.request(ADMIN, "POST", f"{path}/revoke").status_code == HTTPStatus.NO_CONTENT

    assert_refused(world.accept(world.token()), HTTPStatus.NOT_FOUND, "invite_not_found")
    for action in ("revoke", "resend"):
        assert_refused(world.request(OWNER, "POST", f"{path}/{action}"), HTTPStatus.NOT_FOUND, "invite_not_found")
    assert world.role_of(org, INVITEE) is None


@pytest.mark.parametrize(
    ("address", "code"), [("someone.else@example.com", "invite_wrong_account"), (None, "email_not_verified")]
)
def test_only_the_invited_verified_address_can_accept(world: World, org: OrgId, address: str | None, code: str) -> None:
    """Another account holding the link, or one with no verified address, is refused and the invite survives."""
    world.invite(org)
    world.emails[OUTSIDER] = address

    assert_refused(world.accept(world.token(), by=OUTSIDER), HTTPStatus.FORBIDDEN, code)

    assert world.role_of(org, OUTSIDER) is None
    assert world.accept(world.token()).status_code == HTTPStatus.OK


def test_an_accept_with_no_session_is_refused(world: World, org: OrgId) -> None:
    """Holding the link is not enough without signing in."""
    world.invite(org)
    world.application.dependency_overrides.clear()

    assert world.accept(world.token()).status_code == HTTPStatus.UNAUTHORIZED


def test_a_tampered_token_is_refused_without_saying_why(world: World, org: OrgId, tenancy: Tenancy) -> None:
    """A wrong secret, invite, org or shape all answer the same 404."""
    world.invite(org)
    org_part, invite_part, secret = world.token().split(".")
    other = tenancy.create_org("globex", owner=OTHER_OWNER)
    forged = [
        f"{org_part}.{invite_part}.{secret[:-2]}xx",
        f"{org_part}.{'0' * 32}.{secret}",
        f"{other}.{invite_part}.{secret}",
        f"not-an-org.{invite_part}.{secret}",
        f"{org_part}.{invite_part}.",
        f"{org_part}#INVITE.{invite_part}.{secret}",
        "nonsense",
    ]

    answers = [world.accept(token) for token in forged]

    for answer in answers:
        assert_refused(answer, HTTPStatus.NOT_FOUND, "invite_not_found")
    assert len({answer.json()["message"] for answer in answers}) == 1
    assert world.role_of(org, INVITEE) is None
    assert world.role_of(other, INVITEE) is None


def test_another_orgs_invite_is_out_of_reach(world: World, org: OrgId, tenancy: Tenancy) -> None:
    """An owner cannot resend or revoke another org's invite through their own org or the other's."""
    invite_id = world.invite(org).json()["invite_id"]
    own = tenancy.create_org("globex", owner=OTHER_OWNER)

    for org_id in (own, org):
        for action in ("resend", "revoke"):
            answer = world.request(OTHER_OWNER, "POST", f"/v1/orgs/{org_id}/invites/{invite_id}/{action}")
            assert answer.status_code == HTTPStatus.NOT_FOUND

    assert world.request(OTHER_OWNER, "GET", f"/v1/orgs/{own}/invites").json() == []
    assert world.accept(world.token()).status_code == HTTPStatus.OK


def test_accepting_never_changes_an_existing_members_role(world: World, org: OrgId) -> None:
    """A member who opens an invite keeps the role they have."""
    world.emails[VIEWER] = INVITED
    world.invite(org, role="admin")

    assert_refused(world.accept(world.token(), by=VIEWER), HTTPStatus.CONFLICT, "already_member")

    assert world.role_of(org, VIEWER) == "viewer"


@pytest.mark.parametrize("demoted_to", ["member", None])
def test_an_invite_dies_with_its_senders_authority(world: World, org: OrgId, demoted_to: OrgRole | None) -> None:
    """A demoted or removed admin's invite stops working until someone with authority resends it."""
    invite_id = world.invite(org, by=ADMIN).json()["invite_id"]
    if demoted_to is None:
        asyncio.run(world.tenancy.directory.remove_member(org, ADMIN))
    else:
        world.tenancy.add_member(org, ADMIN, demoted_to)

    assert_refused(world.accept(world.token()), HTTPStatus.NOT_FOUND, "invite_not_found")

    world.request(OWNER, "POST", f"/v1/orgs/{org}/invites/{invite_id}/resend")
    assert world.accept(world.token()).status_code == HTTPStatus.OK


@pytest.mark.parametrize("status", ["suspended", "deleting"])
def test_an_unusable_org_admits_nobody(world: World, org: OrgId, status: str) -> None:
    """A suspended or deleting org's invites answer as if they did not exist."""
    world.invite(org)
    asyncio.run(world.tenancy.directory.set_status(org, "suspended" if status == "suspended" else "deleting"))

    assert_refused(world.accept(world.token()), HTTPStatus.NOT_FOUND, "invite_not_found")


def test_the_seat_limit_counts_members_and_live_invites_when_inviting(world: World, org: OrgId) -> None:
    """Five members and one live invite fill six seats; an expired invite holds none."""
    world.seats = 6
    invite_id = world.invite(org).json()["invite_id"]
    assert_refused(world.invite(org, email="b@example.com"), HTTPStatus.PAYMENT_REQUIRED, "seat_limit_reached")
    resend = f"/v1/orgs/{org}/invites/{invite_id}/resend"
    assert world.request(OWNER, "POST", resend).status_code == HTTPStatus.OK

    world.now += timedelta(days=7)
    assert world.invite(org, email="b@example.com").status_code == HTTPStatus.CREATED

    assert_refused(world.request(OWNER, "POST", resend), HTTPStatus.PAYMENT_REQUIRED, "seat_limit_reached")


def test_the_seat_limit_is_checked_again_when_accepting(world: World, org: OrgId) -> None:
    """An org that filled up since refuses the accept and keeps the invite for when a seat frees."""
    world.invite(org)
    world.seats = 5
    assert_refused(world.accept(world.token()), HTTPStatus.PAYMENT_REQUIRED, "seat_limit_reached")

    asyncio.run(world.tenancy.directory.remove_member(org, VIEWER))

    assert world.accept(world.token()).status_code == HTTPStatus.OK


def test_an_org_with_no_paid_plan_has_three_seats(tenancy: Tenancy, client_for: Callable[[str], TestClient]) -> None:
    """The deployed wiring reads the free plan's three seats, counting the owner."""
    org_id = tenancy.create_org("acme")
    path = f"/v1/orgs/{org_id}/invites"
    client = client_for(OWNER)

    answers = [client.post(path, json={"email": f"p{n}@example.com", "role": "member"}) for n in range(3)]

    assert [answer.status_code for answer in answers] == [
        HTTPStatus.CREATED,
        HTTPStatus.CREATED,
        HTTPStatus.PAYMENT_REQUIRED,
    ]
    assert answers[0].json()["email_sent"] is False


def test_a_failed_join_puts_the_invite_back(world: World, org: OrgId, monkeypatch: pytest.MonkeyPatch) -> None:
    """Losing a race with another membership change answers 409 and the link still works after."""
    world.invite(org)

    async def conflict(*_: object) -> None:
        """Refuse the write as a concurrent membership change does."""
        msg = "Another membership change landed first."
        raise MembershipConflict(msg)

    with monkeypatch.context() as patched:
        patched.setattr(world.tenancy.directory, "set_role", conflict)
        assert world.accept(world.token()).status_code == HTTPStatus.CONFLICT

    assert world.accept(world.token()).status_code == HTTPStatus.OK


def test_a_revoke_landing_during_an_accept_wins(world: World, org: OrgId, monkeypatch: pytest.MonkeyPatch) -> None:
    """An invite withdrawn after the accept read it admits nobody."""
    invite_id = world.invite(org).json()["invite_id"]
    list_members = world.tenancy.directory.list_members

    async def revoke_first(org_id: OrgId) -> Sequence[Membership]:
        """Withdraw the invite, then answer the members the accept asked for."""
        await DynamoInviteStore(world.tenancy.flags).remove(org_id, invite_id)
        return await list_members(org_id)

    with monkeypatch.context() as patched:
        patched.setattr(world.tenancy.directory, "list_members", revoke_first)
        assert_refused(world.accept(world.token()), HTTPStatus.NOT_FOUND, "invite_not_found")

    assert world.role_of(org, INVITEE) is None


def during_the_join(
    world: World, monkeypatch: pytest.MonkeyPatch, act: Callable[[], Response], *, fails: bool
) -> list[Response]:
    """Run a request while an accept is adding the member, then let that write land or fail.

    Args:
        world: The world.
        monkeypatch: Replaces the directory's write.
        act: Sends the request.
        fails: Whether adding the member fails afterwards.

    Returns:
        The request's response, once an accept has run.
    """
    set_role = world.tenancy.directory.set_role
    answers: list[Response] = []

    async def interrupted(org_id: OrgId, user_id: str, role: OrgRole) -> Membership:
        """Send the request, then add the member or refuse as a concurrent membership change does."""
        answers.append(await asyncio.to_thread(act))
        if fails:
            msg = "Another membership change landed first."
            raise MembershipConflict(msg)
        return await set_role(org_id, user_id, role)

    monkeypatch.setattr(world.tenancy.directory, "set_role", interrupted)
    return answers


def test_a_revoke_during_a_failing_join_is_final(world: World, org: OrgId, monkeypatch: pytest.MonkeyPatch) -> None:
    """An invite revoked while its accept is failing does not come back."""
    invite_id = world.invite(org).json()["invite_id"]
    base = f"/v1/orgs/{org}/invites"

    with monkeypatch.context() as patched:
        during_the_join(world, patched, lambda: world.request(ADMIN, "POST", f"{base}/{invite_id}/revoke"), fails=True)
        assert world.accept(world.token()).status_code == HTTPStatus.CONFLICT

    assert_refused(world.accept(world.token()), HTTPStatus.NOT_FOUND, "invite_not_found")
    assert world.request(OWNER, "GET", base).json() == []
    assert world.role_of(org, INVITEE) is None


def test_a_revoke_too_late_to_stop_the_join_does_not_claim_success(
    world: World, org: OrgId, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A revoke that lands while the member is being added answers 404, as it does after the accept."""
    invite_id = world.invite(org).json()["invite_id"]
    base = f"/v1/orgs/{org}/invites"

    answers = during_the_join(
        world, monkeypatch, lambda: world.request(ADMIN, "POST", f"{base}/{invite_id}/revoke"), fails=False
    )

    assert world.accept(world.token()).status_code == HTTPStatus.OK
    assert_refused(answers[0], HTTPStatus.NOT_FOUND, "invite_not_found")
    assert world.role_of(org, INVITEE) == "member"
    assert world.request(OWNER, "GET", base).json() == []


def revokes_logged(caplog: pytest.LogCaptureFixture) -> list[tuple[object, object, object]]:
    """Read the revokes recorded so far.

    Args:
        caplog: The captured log.

    Returns:
        Each revoke's invite, actor and whether it landed during an accept.
    """
    records = [vars(record) for record in caplog.records]
    return [
        (each["invite_id"], each["actor"], each["during_accept"])
        for each in records
        if each.get("action") == "invite.revoked"
    ]


@pytest.mark.parametrize("fails", [True, False])
def test_a_revoke_during_a_join_is_recorded(
    world: World, org: OrgId, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, *, fails: bool
) -> None:
    """A revoke that lands while an accept holds the invite is logged once, and the invite is gone."""
    caplog.set_level(logging.INFO, logger="app")
    invite_id = world.invite(org).json()["invite_id"]
    base = f"/v1/orgs/{org}/invites"

    answers = during_the_join(
        world, monkeypatch, lambda: world.request(ADMIN, "POST", f"{base}/{invite_id}/revoke"), fails=fails
    )
    world.accept(world.token())

    assert_refused(answers[0], HTTPStatus.NOT_FOUND, "invite_not_found")
    assert revokes_logged(caplog) == [(invite_id, ADMIN, True)]
    assert world.request(OWNER, "GET", base).json() == []


def test_a_revoke_is_recorded_once_and_only_when_it_removes_an_invite(
    world: World, org: OrgId, caplog: pytest.LogCaptureFixture
) -> None:
    """An ordinary revoke is logged as not during an accept, and revoking again logs nothing."""
    caplog.set_level(logging.INFO, logger="app")
    invite_id = world.invite(org).json()["invite_id"]
    path = f"/v1/orgs/{org}/invites/{invite_id}/revoke"

    statuses = [world.request(ADMIN, "POST", path).status_code for _ in range(2)]

    assert statuses == [HTTPStatus.NO_CONTENT, HTTPStatus.NOT_FOUND]
    assert revokes_logged(caplog) == [(invite_id, ADMIN, False)]


def test_a_link_being_accepted_cannot_be_used_again(world: World, org: OrgId, monkeypatch: pytest.MonkeyPatch) -> None:
    """A second request with the link, sent while the first is adding the member, is refused."""
    world.invite(org)
    token = world.token()

    answers = during_the_join(world, monkeypatch, lambda: world.accept(token), fails=False)

    assert world.accept(token).status_code == HTTPStatus.OK
    assert len(answers) == 1
    assert_refused(answers[0], HTTPStatus.NOT_FOUND, "invite_not_found")


@pytest.mark.parametrize("fails", [True, False])
def test_a_resend_during_a_join_leaves_only_the_new_link_and_only_if_it_fails(
    world: World, org: OrgId, monkeypatch: pytest.MonkeyPatch, *, fails: bool
) -> None:
    """The old link never comes back, and a completed join leaves no invite behind."""
    invite_id = world.invite(org).json()["invite_id"]
    old = world.token()
    base = f"/v1/orgs/{org}/invites"

    with monkeypatch.context() as patched:
        during_the_join(world, patched, lambda: world.request(OWNER, "POST", f"{base}/{invite_id}/resend"), fails=fails)
        assert world.accept(old).status_code == (HTTPStatus.CONFLICT if fails else HTTPStatus.OK)

    if not fails:
        assert world.request(OWNER, "GET", base).json() == []
        asyncio.run(world.tenancy.directory.remove_member(org, INVITEE))
    assert_refused(world.accept(old), HTTPStatus.NOT_FOUND, "invite_not_found")
    assert world.accept(world.token()).status_code == (HTTPStatus.OK if fails else HTTPStatus.NOT_FOUND)


def test_failed_and_capped_mail_is_reported(world: World, org: OrgId) -> None:
    """The invite is kept when its mail fails, and one address gets at most five mails a day from an org."""
    world.sender.fail = True
    created = world.invite(org)
    assert (created.status_code, created.json()["email_sent"]) == (HTTPStatus.CREATED, False)
    world.sender.fail = False
    path = f"/v1/orgs/{org}/invites/{created.json()['invite_id']}/resend"

    outcomes = [world.request(OWNER, "POST", path).json()["email_sent"] for _ in range(6)]

    assert outcomes[0] is True
    assert outcomes[-1] is False
    assert len(world.sender.sent) in {4, 5}


def test_the_token_and_address_stay_out_of_answers_logs_and_storage(
    world: World, org: OrgId, caplog: pytest.LogCaptureFixture
) -> None:
    """The secret leaves only in the mail: not in a response, a log record or the table."""
    caplog.set_level(logging.DEBUG, logger="app")
    caplog.set_level(logging.DEBUG, logger="webbpulse")
    created = world.invite(org)
    token = world.token()
    secret = token.rsplit(".", 1)[1]
    listed = world.request(OWNER, "GET", f"/v1/orgs/{org}/invites")
    stored = json.dumps(world.tenancy.flags.table.scan()["Items"], default=str)
    too_long = world.accept(token * 5)
    accepted = world.accept(token)

    logged = "\n".join(str(vars(record)) for record in caplog.records)
    assert "invite.accepted" in logged
    assert INVITED not in logged
    for text in (created.text, listed.text, stored, too_long.text, accepted.text, logged):
        assert secret not in text


@pytest.mark.parametrize(
    ("changes", "status"),
    [
        ({}, HTTPStatus.OK),
        ({"email_verified": False}, HTTPStatus.FORBIDDEN),
        ({"disabled": True}, HTTPStatus.FORBIDDEN),
        ({"email": "other@example.com"}, HTTPStatus.FORBIDDEN),
    ],
)
def test_the_address_is_read_from_the_identity_users_table(
    world: World,
    org: OrgId,
    identity_client: TestClient,
    changes: dict[str, object],
    status: HTTPStatus,
) -> None:
    """The deployed wiring admits only an enabled user whose stored, verified address is the invited one."""
    for user_id in (MEMBER, VIEWER, BILLING):
        asyncio.run(world.tenancy.directory.remove_member(org, user_id))
    world.invite(org)
    row = {"id": INVITEE, "email": INVITED, "email_verified": True, "disabled": False, **changes}
    Repository(f"{IDENTITY_PREFIX}-users").put(row)
    application = identity_client.app
    assert isinstance(application, FastAPI)
    application.dependency_overrides[caller_claims] = _test_claims

    response = identity_client.post(ACCEPT, json={"token": world.token()}, headers={TEST_USER_HEADER: INVITEE})

    assert response.status_code == status
    assert world.role_of(org, INVITEE) == ("member" if status == HTTPStatus.OK else None)
