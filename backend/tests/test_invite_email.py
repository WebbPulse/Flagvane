"""The invite mailer's send cap when its table cannot be counted in."""

from datetime import UTC, datetime, timedelta
from typing import Final

import pytest
from webbpulse.email_cap import EmailSendCap
from webbpulse.identity import IdentitySettings
from webbpulse.identity.email import RecordingEmailSender
from webbpulse.tenancy.core import Org, new_org_id

from app.invite_email import INVITE_CAPS, INVITE_PURPOSE, InviteMailer
from app.invites import Invite
from tests.conftest import OWNER, RATE_LIMITS_TABLE

NOW: Final = datetime(2027, 1, 1, tzinfo=UTC)


@pytest.mark.usefixtures("tenancy")
@pytest.mark.parametrize(("table", "sent"), [(RATE_LIMITS_TABLE, True), ("flagvane-test-missing-rate-limits", False)])
def test_invite_mail_is_skipped_when_it_cannot_be_counted(table: str, *, sent: bool) -> None:
    """The mailer sends under a working cap, and reports nothing sent when the cap's table is unreachable."""
    settings = IdentitySettings(
        environment="test",
        issuer="https://api.flagvane.test/api/auth",
        audience="flagvane-test-api",
        signing_key_arns=["arn:aws:kms:us-west-2:123456789012:key/00000000-0000-0000-0000-000000000000"],
        product_name="Flagvane",
        frontend_base_url="https://flagvane.test",
    )
    sender = RecordingEmailSender()
    cap = EmailSendCap(INVITE_CAPS, namespace=INVITE_PURPOSE, logical_name=table, prefix="")
    org = Org(org_id=new_org_id(), slug="acme", name="Acme", status="active", created_at=NOW)
    invite = Invite(
        org_id=org.org_id,
        invite_id="invite-1",
        email="invited@example.com",
        role="member",
        invited_by=OWNER,
        created_at=NOW,
        expires_at=NOW + timedelta(days=7),
        token_hash="0" * 64,
    )

    assert InviteMailer(settings, lambda: sender, cap)(org, invite, "token") is sent
    assert (sender.last_for(invite.email) is not None) is sent
