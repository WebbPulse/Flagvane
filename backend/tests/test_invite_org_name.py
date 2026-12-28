"""An org's name in its invite mail: shown when ordinary, left out when a mail client could link it."""

from datetime import UTC, datetime, timedelta
from typing import Final

import pytest
from webbpulse.identity import IdentitySettings
from webbpulse.identity.email import EmailMessage
from webbpulse.tenancy.core import Org, new_org_id

from app.invite_email import render_invite
from app.invites import Invite

NOW: Final = datetime(2027, 1, 1, tzinfo=UTC)


def render(name: str) -> EmailMessage:
    """Render the invite mail of an org.

    Args:
        name: The org's name.

    Returns:
        The message.
    """
    settings = IdentitySettings(
        environment="test",
        issuer="https://api.flagvane.test/api/auth",
        audience="flagvane-test-api",
        signing_key_arns=["arn:aws:kms:us-west-2:123456789012:key/00000000-0000-0000-0000-000000000000"],
        product_name="Flagvane",
        frontend_base_url="https://flagvane.test",
    )
    org = Org(org_id=new_org_id(), slug="acme", name=name, status="active", created_at=NOW)
    invite = Invite(
        org_id=org.org_id,
        invite_id="invite-1",
        email="invited@flagvane.test",
        role="member",
        invited_by="user-owner",
        created_at=NOW,
        expires_at=NOW + timedelta(days=7),
        token_hash="0" * 64,
    )
    return render_invite(settings, org, invite, "token")


@pytest.mark.parametrize(
    "name",
    [
        "Verify at https://evil.example/login",
        "Verify at http://evil",
        "Verify at evil.example",
        "EVIL.EXAMPLE",
        "www.evil.example",
        "evil.example/login",
        "help@evil.example",
        "Verify at 192.0.2.10",
        "evil\uff0eexample",
        "evil\u3002example",
        "evil.\u092d\u093e\u0930\u0924",
        "evil.xn--p1ai",
        "x" * 75 + " evil.example",
    ],
)
def test_a_name_that_could_become_a_link_is_left_out(name: str) -> None:
    """The subject and both bodies name no org when the org's name holds a URL, a domain or an address."""
    message = render(name)

    assert message.subject == "You are invited to join an organization on Flagvane"
    assert "You are invited to join an organization on Flagvane with the role member." in message.text
    for part in (message.subject, message.text, message.html or ""):
        assert "evil" not in part.lower()
        assert "192.0.2.10" not in part


@pytest.mark.parametrize(
    "name",
    ["Acme Inc.", "St. Mary School", "J.P. Morgan", "U.S.A. Team", "No.10 Cafe", "Release 1.2.3", "Wait... what"],
)
def test_an_ordinary_name_with_a_full_stop_is_shown(name: str) -> None:
    """A full stop that makes no domain leaves the name in the subject and both bodies."""
    message = render(name)

    assert message.subject == f"You are invited to join {name} on Flagvane"
    assert f"the organization {name} on Flagvane" in message.text
    assert name in (message.html or "")
