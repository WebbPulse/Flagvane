"""Inviting people to an org by email, and accepting an invite.

``GET`` and ``POST /v1/orgs/{org_id}/invites``, and ``POST`` on an invite's ``/resend`` and
``/revoke``, need ``members:manage``, which only owners and admins hold, and only an owner may
handle an invite to the owner role. No response carries a token; it leaves only in the mail.

``POST /me/invites/accept`` takes the token in its body, so no access log records it, and joins
the caller to the invite's org when their verified address is the one invited.
"""

from datetime import UTC, datetime
from functools import cache
from typing import Annotated, Final

from fastapi import APIRouter, Depends, Path, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field
from webbpulse.billing.stripe import BillingService
from webbpulse.dynamodb import Repository
from webbpulse.email_cap import EmailSendCap
from webbpulse.http import ErrorSpec, ExceptionMap
from webbpulse.identity.email import EmailSender, build_email_sender
from webbpulse.tenancy.core import Org, OrgContext, OrgId, OrgRole
from webbpulse.tenancy.fastapi import require_org_permission
from webbpulse.tenancy.store import OrgDirectory

from app.billing import seat_limit
from app.config import Settings
from app.identity import build_identity_settings, verified_email_lookup
from app.invite_email import INVITE_CAPS, INVITE_PURPOSE, InviteMailer
from app.invite_store import DynamoInviteStore
from app.invites import (
    MANAGE_PERMISSION,
    AlreadyInvitedError,
    AlreadyMemberError,
    Invite,
    InviteEmailNotVerifiedError,
    InviteExpiredError,
    InviteMail,
    InviteNotFoundError,
    InviteService,
    InviteWrongAccountError,
    SeatLimitReachedError,
    SentInvite,
)
from app.me_routes import OrgSummary, caller_subject, org_summary
from app.routes import PREFIX

INVITES_STATE: Final = "invites"
"""The ``app.state`` attribute holding the ``InviteService``."""

INVITE_EXCEPTIONS: Final[ExceptionMap] = {
    InviteNotFoundError: ErrorSpec(404, message="This invite is no longer valid.", error_code="invite_not_found"),
    InviteExpiredError: ErrorSpec(
        410, message="This invite has expired; ask for a new one.", error_code="invite_expired"
    ),
    InviteWrongAccountError: ErrorSpec(
        403, message="This invite was sent to a different email address.", error_code="invite_wrong_account"
    ),
    InviteEmailNotVerifiedError: ErrorSpec(
        403, message="Verify your email address before accepting an invite.", error_code="email_not_verified"
    ),
    AlreadyInvitedError: ErrorSpec(
        409, message="That address already has a pending invite; resend it instead.", error_code="already_invited"
    ),
    AlreadyMemberError: ErrorSpec(409, message="You already belong to this org.", error_code="already_member"),
    SeatLimitReachedError: ErrorSpec(
        402, message="The org's plan has no free seat for another member.", error_code="seat_limit_reached"
    ),
}
"""How the invite refusals render."""

EMAIL_PATTERN: Final = (
    r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@"
    r"[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)+$"
)
"""The HTML standard's email address, needing a dotted domain."""

invite_router = APIRouter(prefix=f"{PREFIX}/invites", tags=["invites"])
"""The routes over one org's invites, mounted behind the shared org context."""

accept_router = APIRouter(prefix="/me/invites", tags=["invites"])
"""The signed-in invitee's route."""


def invite_service(request: Request) -> InviteService:
    """Return the application's invite service.

    Args:
        request: The incoming request.

    Returns:
        The service held on ``app.state``.
    """
    service: InviteService = getattr(request.app.state, INVITES_STATE)
    return service


Invites = Annotated[InviteService, Depends(invite_service)]
"""The application's invite service."""

Inviter = Annotated[OrgContext, Depends(require_org_permission(MANAGE_PERMISSION))]
"""A caller whose role may manage the org's members."""

InviteId = Annotated[str, Path(min_length=1, max_length=64)]
"""The id of the invite a route acts on."""


class InviteCreate(BaseModel):
    """The body of ``POST /v1/orgs/{org_id}/invites``.

    Attributes:
        email: The address to invite.
        role: The role accepting grants.
    """

    model_config = ConfigDict(extra="forbid", strict=True)

    email: Annotated[str, Field(max_length=254, pattern=EMAIL_PATTERN)]
    role: OrgRole


class InviteAccept(BaseModel):
    """The body of ``POST /me/invites/accept``.

    Attributes:
        token: The token from the invite link.
    """

    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)

    token: Annotated[str, Field(min_length=1, max_length=256, repr=False)]


class PendingInvite(BaseModel):
    """One pending invite on the wire.

    Attributes:
        invite_id: The invite's id.
        email: The invited address.
        role: The role accepting grants.
        invited_by: The user id of the member who last sent it.
        created_at: When it was first sent.
        expires_at: When it can no longer be accepted.
        expired: Whether that time has passed; resending renews it.
    """

    model_config = ConfigDict(frozen=True)

    invite_id: str
    email: str
    role: OrgRole
    invited_by: str
    created_at: datetime
    expires_at: datetime
    expired: bool


class InviteDelivery(PendingInvite):
    """An invite that was just created or resent.

    Attributes:
        email_sent: Whether the mail provider accepted the message; when false, resend later.
    """

    email_sent: bool


def pending_invite(invite: Invite) -> PendingInvite:
    """Render an invite on the wire, without its token hash.

    Args:
        invite: The invite.

    Returns:
        The invite's public fields.
    """
    return PendingInvite(
        invite_id=invite.invite_id,
        email=invite.email,
        role=invite.role,
        invited_by=invite.invited_by,
        created_at=invite.created_at,
        expires_at=invite.expires_at,
        expired=invite.expired(datetime.now(UTC)),
    )


def invite_delivery(sent: SentInvite) -> InviteDelivery:
    """Render an invite that was just mailed.

    Args:
        sent: The invite and whether its mail went.

    Returns:
        The invite's public fields and the delivery outcome.
    """
    return InviteDelivery(**pending_invite(sent.invite).model_dump(), email_sent=sent.email_sent)


@invite_router.get("")
async def list_invites(ctx: Inviter, invites: Invites) -> list[PendingInvite]:
    """List the org's pending invites, oldest first.

    Args:
        ctx: The caller's org context.
        invites: The invite service.

    Returns:
        Every invite not yet accepted or revoked, expired ones included.
    """
    return [pending_invite(invite) for invite in await invites.pending(ctx)]


@invite_router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    responses={
        status.HTTP_402_PAYMENT_REQUIRED: {"description": "The org's plan has no free seat."},
        status.HTTP_403_FORBIDDEN: {"description": "The caller may not invite someone to this role."},
        status.HTTP_409_CONFLICT: {"description": "The address already has a pending invite."},
    },
)
async def create_invite(ctx: Inviter, invites: Invites, body: InviteCreate) -> InviteDelivery:
    """Invite an address to the org and mail it a link.

    Args:
        ctx: The caller's org context.
        invites: The invite service.
        body: The address and the role.

    Returns:
        The invite, and whether its mail went.
    """
    return invite_delivery(await invites.create(ctx, body.email, body.role))


@invite_router.post(
    "/{invite_id}/resend",
    responses={
        status.HTTP_402_PAYMENT_REQUIRED: {"description": "The org's plan has no free seat."},
        status.HTTP_403_FORBIDDEN: {"description": "The caller may not invite someone to this role."},
        status.HTTP_404_NOT_FOUND: {"description": "The org has no such pending invite."},
    },
)
async def resend_invite(ctx: Inviter, invites: Invites, invite_id: InviteId) -> InviteDelivery:
    """Mail an invite again with a new link and expiry; the earlier link stops working.

    Args:
        ctx: The caller's org context.
        invites: The invite service.
        invite_id: The invite.

    Returns:
        The invite, and whether its mail went.
    """
    return invite_delivery(await invites.resend(ctx, invite_id))


@invite_router.post(
    "/{invite_id}/revoke",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    responses={
        status.HTTP_403_FORBIDDEN: {"description": "The caller may not revoke an invite to this role."},
        status.HTTP_404_NOT_FOUND: {"description": "The org has no such pending invite."},
    },
)
async def revoke_invite(ctx: Inviter, invites: Invites, invite_id: InviteId) -> None:
    """Withdraw a pending invite, so its link stops working.

    Args:
        ctx: The caller's org context.
        invites: The invite service.
        invite_id: The invite.
    """
    await invites.revoke(ctx, invite_id)


@accept_router.post(
    "/accept",
    responses={
        status.HTTP_401_UNAUTHORIZED: {"description": "No verified session."},
        status.HTTP_402_PAYMENT_REQUIRED: {"description": "The org's plan has no free seat."},
        status.HTTP_403_FORBIDDEN: {"description": "The caller's verified address is not the one invited."},
        status.HTTP_404_NOT_FOUND: {"description": "The link is unknown, used, revoked or replaced."},
        status.HTTP_409_CONFLICT: {"description": "The caller already belongs to the org, or the join raced."},
        status.HTTP_410_GONE: {"description": "The invite has expired."},
    },
)
async def accept_invite(
    subject: Annotated[str, Depends(caller_subject)], invites: Invites, body: InviteAccept
) -> OrgSummary:
    """Join the org an invite link is for.

    Args:
        subject: The caller's user id.
        invites: The invite service.
        body: The token from the link.

    Returns:
        The org the caller now belongs to, and their role in it.
    """
    org, membership = await invites.accept(subject, body.token)
    return org_summary(org, membership)


def _no_mail(_org: Org, _invite: Invite, _token: str) -> bool:
    """Send nothing, where the identity routes and their mail path are off.

    Args:
        _org: The org the invite is to.
        _invite: The invite.
        _token: The invite's token.

    Returns:
        False.
    """
    return False


def build_invite_mail(settings: Settings) -> InviteMail:
    """Build what mails invites, over the identity mail path.

    Args:
        settings: The application settings naming the rate-limits table.

    Returns:
        The mailer, whose SES client is built on the first send, or one sending nothing while the
        identity routes are off.
    """
    if not settings.identity_enabled:
        return _no_mail
    identity_settings = build_identity_settings()

    @cache
    def sender() -> EmailSender | None:
        """Build the identity mail sender once.

        Returns:
            The sender, or ``None`` when no from address is configured.
        """
        return build_email_sender(identity_settings)

    cap = EmailSendCap(INVITE_CAPS, namespace=INVITE_PURPOSE, logical_name=settings.rate_limits_table, prefix="")
    return InviteMailer(identity_settings, sender, cap)


def build_invite_service(
    settings: Settings, directory: OrgDirectory, billing: BillingService, flags: Repository
) -> InviteService:
    """Build the invite service the deployed API uses.

    Args:
        settings: The application settings.
        directory: The org directory.
        billing: The billing service the seat limit is read from.
        flags: The repository over the org-scoped flags table.

    Returns:
        The service.
    """

    async def seats(org_id: OrgId) -> int | None:
        """Read an org's seat limit from its plan.

        Args:
            org_id: The org.

        Returns:
            The limit, or ``None`` for no limit.
        """
        return seat_limit(await billing.entitlements(org_id))

    return InviteService(
        DynamoInviteStore(flags),
        directory,
        seat_limit=seats,
        verified_email=verified_email_lookup(settings),
        mail=build_invite_mail(settings),
    )
