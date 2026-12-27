"""Registration and org invites on staging, walked through the links in the mail they really send.

One person registers in the console, verifies through the emailed link and creates an org. They
invite a second person, who opens the emailed invite, registers and verifies in the same tab,
signs in and accepts. Both addresses are `+tag` forms of the PLAT-957 test inbox, made up for
this run; `e2e.mail_inbox` says which messages count.

The org is deleted afterwards. The two accounts stay, since no route deletes a registered
account: they are synthetic, and their random passwords are never kept.

The journey is report-only until CI-calibrated: a failure is recorded as XFAIL and does not
fail the run.
"""

from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from typing import Any, Final

import pytest
from playwright.sync_api import Page
from pydantic import BaseModel
from webbpulse.e2e import Credentials, E2EEnvironment, LoginForm
from webbpulse.e2e.client import E2EClient
from webbpulse.e2e.ephemeral import generate_password
from webbpulse.e2e.identity import login

from e2e.console.emailed_link_pages import EmailedLinkPages, private_step
from e2e.isolation_cases import create_org, org_slug
from e2e.mail_inbox import (
    INBOX_REGION,
    INVITE_LINK_PATH,
    VERIFY_LINK_PATH,
    MailedLink,
    MailInbox,
    reader_credentials,
    run_address,
)
from e2e.tenant_path import find_listed_org

pytestmark = [
    pytest.mark.e2e_writes,
    pytest.mark.xfail(
        reason="FLAG-201 emailed-link journey is report-only until CI-calibrated on staging.", strict=False
    ),
]

CLOCK_SKEW: Final = timedelta(minutes=1)
"""How far the runner's clock may run ahead of S3's."""


class _InviteDelivery(BaseModel):
    """The part of a created invite the journey reads."""

    email_sent: bool


@pytest.fixture
def inbox(e2e_env: E2EEnvironment, boto3_session: Any) -> MailInbox:  # noqa: ANN401
    """The staging test inbox, read through its own role.

    Args:
        e2e_env: The run's environment.
        boto3_session: The run's AWS session.

    Returns:
        The inbox, from now on.
    """
    if e2e_env.environment != "staging":
        pytest.skip("Only staging sends mail to the test inbox.")
    credentials = reader_credentials(boto3_session.client("sts"), e2e_env.run_id)
    with private_step("Opening the inbox"):
        client = boto3_session.client(
            "s3",
            region_name=INBOX_REGION,
            aws_access_key_id=credentials["AccessKeyId"],
            aws_secret_access_key=credentials["SecretAccessKey"],
            aws_session_token=credentials["SessionToken"],
        )
    return MailInbox(client, e2e_env.web_base_url.rstrip("/"), since=datetime.now(UTC) - CLOCK_SKEW)


@pytest.fixture
def pages(console_page: Page, login_form: LoginForm) -> EmailedLinkPages:
    """The journey's pages in a fresh signed-out tab.

    Args:
        console_page: The tab.
        login_form: The console's login form.

    Returns:
        The page object.
    """
    return EmailedLinkPages(console_page, login_form)


def _new_person(run_id: str) -> Credentials:
    """Make up an account for this run.

    Args:
        run_id: The run's id.

    Returns:
        Its address and password.
    """
    return Credentials(email=run_address(run_id), password=generate_password())


def _mailed_link(inbox: MailInbox, person: Credentials, path: str) -> MailedLink:
    """Wait for the link mailed to a person, without showing a message if reading one fails.

    Args:
        inbox: The staging test inbox.
        person: Whose mail to wait for.
        path: The console page the link opens.

    Returns:
        The link.
    """
    with private_step(f"Waiting for the mail linking to {path}"):
        return inbox.wait_for_link(person.email, path)


def _client_of(anon: E2EClient, person: Credentials) -> E2EClient:
    """Sign a person in to the API, without showing their password if it fails.

    Args:
        anon: The anonymous client.
        person: Who to sign in.

    Returns:
        Their client.
    """
    with private_step("Signing in to the API"):
        return login(anon, person.email, person.password).client


def _send_invite(owner: E2EClient, org_id: str, address: str) -> None:
    """Invite an address to an org as a member, and require the mail to have been accepted.

    Args:
        owner: The org owner's client.
        org_id: The org.
        address: The address to invite.
    """
    response = owner.request("POST", f"/v1/orgs/{org_id}/invites", json={"email": address, "role": "member"})
    if response.status_code != HTTPStatus.CREATED:
        pytest.fail(f"Creating the invite answered {response.status_code}.")
    if not _InviteDelivery.model_validate_json(response.text).email_sent:
        pytest.fail("The invite was created, but SES did not accept its mail.")


def test_emailed_links_verify_an_account_and_accept_an_invite(
    request: pytest.FixtureRequest,
    pages: EmailedLinkPages,
    e2e_env: E2EEnvironment,
    anon: E2EClient,
    inbox: MailInbox,
) -> None:
    """A registered address verifies through its mail, and an invited one joins the org through its own.

    Args:
        request: The pytest request, for teardown warnings.
        pages: The journey's pages, signed out.
        e2e_env: The run's environment.
        anon: The anonymous client.
        inbox: The staging test inbox.
    """
    inviter = _new_person(e2e_env.run_id)
    invitee = _new_person(e2e_env.run_id)

    pages.register(inviter)
    pages.verify(_mailed_link(inbox, inviter, VERIFY_LINK_PATH))
    owner = _client_of(anon, inviter)

    org = create_org(owner, org_slug(e2e_env.run_id, "mail"))
    try:
        _send_invite(owner, org.org_id, invitee.email)
        pages.open_invite_signed_out(_mailed_link(inbox, invitee, INVITE_LINK_PATH))
        pages.register(invitee)
        pages.verify(_mailed_link(inbox, invitee, VERIFY_LINK_PATH))
        pages.sign_in(e2e_env, invitee)
        pages.accept_invite(org.name)
        find_listed_org(_client_of(anon, invitee), org_id=org.org_id)
    finally:
        response = owner.request("DELETE", f"/v1/orgs/{org.org_id}")
        if response.status_code not in {HTTPStatus.OK, HTTPStatus.NOT_FOUND}:
            request.config.issue_config_time_warning(
                UserWarning(f"Deleting emailed-link org {org.org_id} answered {response.status_code}."),
                stacklevel=2,
            )
