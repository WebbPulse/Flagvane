"""The invite mail: the identity mails' branding and SES sender, under a send cap of its own.

The token travels in the link's fragment, which a browser never sends to a server, so it reaches
no CDN or API access log.
"""

from collections.abc import Callable
from typing import Final

from webbpulse.email_cap import EmailCapLimits, EmailCapPolicy, EmailSendCap
from webbpulse.email_layout import Button, Heading, Paragraph
from webbpulse.identity import IdentitySettings
from webbpulse.identity.email import (
    CappedEmailSender,
    EmailMessage,
    EmailSender,
    deliver,
    email_brand,
    render_branded,
)
from webbpulse.tenancy.core import Org

from app.invites import Invite

INVITE_LINK_PATH: Final = "/invites"
"""The console page an invite link opens; the token follows as the fragment."""

INVITE_PURPOSE: Final = "org_invite"
"""The ``purpose`` tag invite mail carries."""

INVITE_CAPS: Final = EmailCapPolicy(standard=EmailCapLimits(per_recipient=5, per_tenant=50, daily=1000))
"""Invite mail allowed a day: to one address from one org, from one org, and in all."""

_MAX_NAME: Final = 80


def display_name(name: str) -> str:
    """Make an org's name, which its owner chose, safe for a subject line.

    Args:
        name: The org's name.

    Returns:
        The name on one line, without control characters, shortened when long.
    """
    line = " ".join("".join(char if char.isprintable() else " " for char in name).split())
    return line if len(line) <= _MAX_NAME else f"{line[: _MAX_NAME - 1]}…"


def render_invite(settings: IdentitySettings, org: Org, invite: Invite, token: str) -> EmailMessage:
    """Render the invite message.

    Args:
        settings: The issuer settings naming the product, its branding and the console's URL.
        org: The org the invite is to.
        invite: The invite.
        token: The invite's token.

    Returns:
        The message.
    """
    name = display_name(org.name)
    product = settings.product_name or "the console"
    link = f"{settings.frontend_base_url.rstrip('/')}{INVITE_LINK_PATH}#{token}"
    return render_branded(
        email_brand(settings),
        to=invite.email,
        subject=f"You are invited to join {name} on {product}",
        preheader=f"Accept the invite to join {name}.",
        blocks=[
            Heading(f"Join {name} on {product}"),
            Paragraph(f"You are invited to join the organization {name} on {product} with the role {invite.role}."),
            Paragraph(f"Sign in or register with {invite.email} to accept."),
            Button("Accept the invite", link, show_url=True),
            Paragraph(f"The link works once and expires on {invite.expires_at:%d %B %Y at %H:%M} UTC."),
            Paragraph("If you were not expecting this, you can ignore this message.", muted=True),
        ],
        tags={"purpose": INVITE_PURPOSE},
    )


class InviteMailer:
    """Mails invites through the identity mail path, capped per address, per org and in all."""

    def __init__(self, settings: IdentitySettings, sender: Callable[[], EmailSender | None], cap: EmailSendCap) -> None:
        """Build the mailer.

        Args:
            settings: The issuer settings the message is rendered from.
            sender: Answers the sender, or ``None`` where this environment sends no mail. Called on
                each send, so building it can wait for the first.
            cap: Counts invite mail.
        """
        self._settings = settings
        self._sender = sender
        self._cap = cap

    def __call__(self, org: Org, invite: Invite, token: str) -> bool:
        """Mail an invite, never raising.

        Args:
            org: The org the invite is to.
            invite: The invite.
            token: The invite's token.

        Returns:
            Whether the provider accepted the message.
        """
        sender = self._sender()
        capped = (
            None
            if sender is None
            else CappedEmailSender(sender, self._cap, default_tenant=org.org_id, raise_on_cap=True)
        )
        return deliver(capped, render_invite(self._settings, org, invite, token), event="invite.send")
