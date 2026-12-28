"""Invites to an org by email: the model, the token, and the rules for sending, revoking and accepting one.

This module, ``app.invite_store`` and ``app.invite_email`` import nothing of Flagvane's own, so
they can move to the shared tenancy package (PLAT-215). A product supplies the seat limit, the
lookup of a user's verified address and the mail, and mounts its own routes.

An invite exists only while it is pending. Accepting or revoking one deletes it, so a used or
revoked token is indistinguishable from one that never existed. While an accept is adding the
member the invite stays stored and marked, so a revoke can still delete it for good. The token
names the org and the invite and carries a 256-bit secret, and only the secret's SHA-256 is stored.
"""

import asyncio
import hashlib
import hmac
import re
import secrets
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Final, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field
from webbpulse.logging import get_logger
from webbpulse.tenancy.core import (
    ROLE_PERMISSIONS,
    Forbidden,
    InvalidOrgId,
    Membership,
    Org,
    OrgContext,
    OrgId,
    OrgPermission,
    OrgRole,
    TenancyError,
    can_in_org,
    parse_org_id,
)
from webbpulse.tenancy.store import OrgDirectory

INVITE_TTL: Final = timedelta(days=7)
"""How long an invite can be accepted after it was last sent."""

MANAGE_PERMISSION: Final[OrgPermission] = "members:manage"
"""The shared permission inviting someone needs, held by owners and admins only."""

OWNER_ROLE: Final[OrgRole] = "owner"
"""The role only an owner may offer."""

_SECRET_BYTES: Final = 32
_INVITE_ID: Final = re.compile(r"[0-9a-f]{32}")
_TOKEN_PARTS: Final = 3

_log = get_logger(__name__)


class InviteError(TenancyError):
    """An invite could not be sent, changed or accepted."""


class InviteNotFoundError(InviteError):
    """No pending invite matches: it never existed, was used, was revoked, or its link was replaced."""


class InviteExpiredError(InviteError):
    """The invite's time to accept has passed."""


class InviteWrongAccountError(InviteError):
    """The signed-in user's address is not the one invited."""


class InviteEmailNotVerifiedError(InviteError):
    """The signed-in user has no verified address to match the invite against."""


class AlreadyInvitedError(InviteError):
    """The address already has a pending invite to the org."""


class AlreadyMemberError(InviteError):
    """The signed-in user already belongs to the org."""


class SeatLimitReachedError(InviteError):
    """The org has no free seat for another member."""


class Invite(BaseModel):
    """One pending invite.

    Attributes:
        org_id: The org the invite is to.
        invite_id: The invite's random id.
        email: The invited address, normalised.
        role: The role accepting grants.
        invited_by: The user id of the member who last sent it.
        created_at: When it was first sent.
        expires_at: When it can no longer be accepted.
        token_hash: The SHA-256 of the secret in the emailed link.
        accept_id: The random id of the accept now adding the member, or ``None`` when the link is free to use.
    """

    model_config = ConfigDict(frozen=True)

    org_id: OrgId
    invite_id: str
    email: str
    role: OrgRole
    invited_by: str
    created_at: datetime
    expires_at: datetime
    token_hash: str = Field(repr=False)
    accept_id: str | None = None

    def expired(self, now: datetime) -> bool:
        """Whether the invite can no longer be accepted.

        Args:
            now: The current time.

        Returns:
            True once ``expires_at`` has been reached.
        """
        return now >= self.expires_at


@dataclass(frozen=True, slots=True)
class InviteToken:
    """The parts of the token an invite link carries.

    Attributes:
        org_id: The org the invite is to.
        invite_id: The invite's id.
        secret: The secret proving the holder received the link.
    """

    org_id: OrgId
    invite_id: str
    secret: str = field(repr=False)

    def encode(self) -> str:
        """Join the parts into the text the link carries.

        Returns:
            The token.
        """
        return f"{self.org_id}.{self.invite_id}.{self.secret}"

    @classmethod
    def parse(cls, value: str) -> "InviteToken":
        """Read a token back into its parts.

        Args:
            value: The token as the link carried it.

        Returns:
            The parts.

        Raises:
            InviteNotFoundError: When the text is not shaped like a token.
        """
        parts = value.split(".")
        if len(parts) != _TOKEN_PARTS or not _INVITE_ID.fullmatch(parts[1]) or not parts[2]:
            raise _not_found()
        try:
            org_id = parse_org_id(parts[0])
        except InvalidOrgId as exc:
            raise _not_found() from exc
        return cls(org_id=org_id, invite_id=parts[1], secret=parts[2])


type InviteRemoval = Literal["removed", "claimed", "absent"]
"""What deleting an invite found: a usable invite, one being accepted, or none."""


class InviteStore(Protocol):
    """Where pending invites live. Every call names the org, and no call can reach another org's invites."""

    async def add(self, invite: Invite) -> None:
        """Store a new invite.

        Args:
            invite: The invite.
        """
        ...

    async def get(self, org_id: OrgId, invite_id: str) -> Invite | None:
        """Read one invite of an org.

        Args:
            org_id: The org.
            invite_id: The invite's id.

        Returns:
            The invite, or ``None`` when the org has no such pending invite.
        """
        ...

    async def list(self, org_id: OrgId) -> Sequence[Invite]:
        """Read every pending invite of an org, expired ones included.

        Args:
            org_id: The org.

        Returns:
            The invites, in no particular order.
        """
        ...

    async def replace(self, invite: Invite, *, token_hash: str) -> bool:
        """Overwrite an invite only while it still carries a given token hash.

        Args:
            invite: The invite's new state.
            token_hash: The hash the stored invite must still carry.

        Returns:
            False when the invite was used, revoked or replaced first.
        """
        ...

    async def claim(self, invite: Invite, accept_id: str) -> bool:
        """Mark an invite as being accepted, only while it carries this token hash and no other mark.

        Args:
            invite: The invite as read.
            accept_id: The accept's random id.

        Returns:
            False when the invite was used, revoked, replaced or claimed first.
        """
        ...

    async def release(self, invite: Invite, accept_id: str) -> bool:
        """Make a claimed invite usable again, only while it still carries this accept's mark.

        Args:
            invite: The invite as read before it was claimed.
            accept_id: The accept's random id.

        Returns:
            False when the invite was revoked or replaced since, which is left as it is.
        """
        ...

    async def remove(self, org_id: OrgId, invite_id: str) -> InviteRemoval:
        """Delete an invite whatever token or mark it carries.

        Args:
            org_id: The org.
            invite_id: The invite's id.

        Returns:
            ``removed`` when a usable invite was deleted, ``claimed`` when the one deleted was being
            accepted, and ``absent`` when there was none.
        """
        ...


type SeatLimit = Callable[[OrgId], Awaitable[int | None]]
"""Answers how many members an org may have, or ``None`` for no limit."""

type VerifiedEmailLookup = Callable[[str], str | None]
"""Answers a user id's verified address, or ``None`` when the user has none."""

type InviteMail = Callable[[Org, Invite, str], bool]
"""Mails an invite with its token to the invited address, answering whether it went, without raising."""


@dataclass(frozen=True, slots=True)
class SentInvite:
    """An invite that was just created or resent.

    Attributes:
        invite: The invite.
        email_sent: Whether the mail provider accepted the message.
    """

    invite: Invite
    email_sent: bool


def normalise_email(email: str) -> str:
    """Put an address in the form invites are stored and matched in.

    Args:
        email: The address.

    Returns:
        The address trimmed and lower-cased, as the identity package normalises it.
    """
    return email.strip().lower()


def hash_secret(secret: str) -> str:
    """Hash a token's secret for storage.

    Args:
        secret: The secret, which carries 256 bits of entropy and so needs no slow hash.

    Returns:
        The SHA-256 as hex.
    """
    return hashlib.sha256(secret.encode()).hexdigest()


def assert_may_offer(ctx: OrgContext, role: OrgRole) -> None:
    """Refuse a caller handling an invite to a role they may not grant.

    Args:
        ctx: The caller's org context.
        role: The role the invite offers.

    Raises:
        Forbidden: When the caller cannot manage members, or is not an owner and the role is owner.
    """
    if not _may_offer(ctx.role, role):
        raise Forbidden(MANAGE_PERMISSION)


def _may_offer(holder: OrgRole, offered: OrgRole) -> bool:
    """Whether a member's role lets them grant another role.

    Args:
        holder: The member's role.
        offered: The role to grant.

    Returns:
        True for an owner, and for an admin offering anything but owner.
    """
    if offered == OWNER_ROLE:
        return holder == OWNER_ROLE
    return MANAGE_PERMISSION in ROLE_PERMISSIONS[holder]


def _not_found() -> InviteNotFoundError:
    """Build the one refusal every unusable link gets, so it says nothing about why.

    Returns:
        The error.
    """
    return InviteNotFoundError("No such pending invite.")


class InviteService:
    """Sends, lists, resends, revokes and accepts an org's invites."""

    def __init__(  # noqa: PLR0913
        self,
        store: InviteStore,
        directory: OrgDirectory,
        *,
        seat_limit: SeatLimit,
        verified_email: VerifiedEmailLookup,
        mail: InviteMail,
        ttl: timedelta = INVITE_TTL,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        """Build the service.

        Args:
            store: Where pending invites live.
            directory: The org directory accepted invites add members to.
            seat_limit: Answers how many members an org may have.
            verified_email: Answers a user's verified address.
            mail: Mails an invite.
            ttl: How long an invite can be accepted after it was last sent.
            clock: The current time.
        """
        self._store = store
        self._directory = directory
        self._seat_limit = seat_limit
        self._verified_email = verified_email
        self._mail = mail
        self._ttl = ttl
        self._clock = clock

    async def create(self, ctx: OrgContext, email: str, role: OrgRole) -> SentInvite:
        """Invite an address to the caller's org and mail it a link.

        An expired invite to the same address is replaced.

        Args:
            ctx: The caller's org context.
            email: The address to invite.
            role: The role accepting grants.

        Returns:
            The invite, and whether its mail went.

        Raises:
            Forbidden: When the caller may not grant the role.
            AlreadyInvitedError: When the address has a pending invite.
            SeatLimitReachedError: When members and pending invites already fill the org's seats.
        """
        assert_may_offer(ctx, role)
        now = self._clock()
        address = normalise_email(email)
        invites = await self._store.list(ctx.org_id)
        earlier = [invite for invite in invites if invite.email == address]
        if any(not invite.expired(now) for invite in earlier):
            msg = "That address already has a pending invite."
            raise AlreadyInvitedError(msg)
        await self._assert_seat_to_offer(ctx.org_id, invites, now)
        for invite in earlier:
            await self._store.remove(ctx.org_id, invite.invite_id)
        token = InviteToken(ctx.org_id, secrets.token_hex(16), secrets.token_urlsafe(_SECRET_BYTES))
        invite = Invite(
            org_id=ctx.org_id,
            invite_id=token.invite_id,
            email=address,
            role=role,
            invited_by=ctx.user_id,
            created_at=now,
            expires_at=now + self._ttl,
            token_hash=hash_secret(token.secret),
        )
        await self._store.add(invite)
        return await self._send(ctx, invite, token, "created")

    async def pending(self, ctx: OrgContext) -> Sequence[Invite]:
        """List the org's pending invites, oldest first, expired ones included so they can be resent.

        Args:
            ctx: The caller's org context.

        Returns:
            The invites.
        """
        invites = await self._store.list(ctx.org_id)
        return sorted(invites, key=lambda invite: (invite.created_at, invite.invite_id))

    async def resend(self, ctx: OrgContext, invite_id: str) -> SentInvite:
        """Mail an invite again with a new link and a new expiry; the earlier link stops working.

        Args:
            ctx: The caller's org context, who becomes the invite's sender.
            invite_id: The invite.

        Returns:
            The invite, and whether its mail went.

        Raises:
            InviteNotFoundError: When the org has no such pending invite.
            Forbidden: When the caller may not grant the invite's role.
            SeatLimitReachedError: When members and other pending invites already fill the org's seats.
        """
        current = await self._existing(ctx, invite_id)
        now = self._clock()
        others = [invite for invite in await self._store.list(ctx.org_id) if invite.invite_id != invite_id]
        await self._assert_seat_to_offer(ctx.org_id, others, now)
        token = InviteToken(ctx.org_id, invite_id, secrets.token_urlsafe(_SECRET_BYTES))
        renewed = current.model_copy(
            update={
                "invited_by": ctx.user_id,
                "expires_at": now + self._ttl,
                "token_hash": hash_secret(token.secret),
            }
        )
        if not await self._store.replace(renewed, token_hash=current.token_hash):
            raise _not_found()
        return await self._send(ctx, renewed, token, "resent")

    async def revoke(self, ctx: OrgContext, invite_id: str) -> None:
        """Withdraw a pending invite, so its link stops working for good.

        An invite an accept has already claimed is deleted too, so it cannot come back if that
        accept fails. It is recorded, but answers as an accepted one does, because the person may still
        join.

        Args:
            ctx: The caller's org context.
            invite_id: The invite.

        Raises:
            InviteNotFoundError: When the org has no such pending invite, including one just accepted
                or being accepted.
            Forbidden: When the caller may not grant the invite's role.
        """
        invite = await self._existing(ctx, invite_id)
        removal = await self._store.remove(ctx.org_id, invite_id)
        if removal != "absent":
            self._record("revoked", invite, ctx.user_id, during_accept=removal == "claimed")
        if removal != "removed":
            raise _not_found()

    async def accept(self, user_id: str, value: str) -> tuple[Org, Membership]:
        """Join the org an invite link is for, as the signed-in user.

        The invite is claimed before the member is added and deleted after, so of two requests with
        one link only one joins, and a revoke that lands first wins. If adding the member fails the
        claim is released, unless the invite was revoked or resent meanwhile. The member who last
        sent the invite must still be allowed to grant its role, so a removed or demoted admin
        leaves no working invites behind.

        Args:
            user_id: The signed-in user.
            value: The token from the link.

        Returns:
            The org and the new membership.

        Raises:
            InviteNotFoundError: When the link is unknown, used, revoked, replaced or no longer
                backed by its sender, or the org is suspended or deleted.
            InviteEmailNotVerifiedError: When the user has no verified address.
            InviteWrongAccountError: When the user's address is not the invited one.
            InviteExpiredError: When the invite's time has passed.
            AlreadyMemberError: When the user already belongs to the org.
            SeatLimitReachedError: When the org's members already fill its seats.
            webbpulse.tenancy.core.MembershipConflict: When another membership change landed first.
        """
        token = InviteToken.parse(value)
        org = await self._directory.get_org(token.org_id)
        if org is None or not can_in_org(OWNER_ROLE, org.status, MANAGE_PERMISSION):
            raise _not_found()
        member = await self._directory.get_membership(org.org_id, user_id)
        invite = await self._store.get(org.org_id, token.invite_id)
        if invite is None or not hmac.compare_digest(invite.token_hash, hash_secret(token.secret)):
            if member is not None:
                raise _already_member()
            raise _not_found()
        await self._assert_addressee(user_id, invite)
        if member is not None:
            raise _already_member()
        if invite.expired(self._clock()):
            msg = "The invite has expired."
            raise InviteExpiredError(msg)
        members = await self._directory.list_members(org.org_id)
        sender = next((each for each in members if each.user_id == invite.invited_by), None)
        if sender is None or not _may_offer(sender.role, invite.role):
            raise _not_found()
        await self._assert_seats(org.org_id, len(members))
        accept_id = secrets.token_hex(16)
        if not await self._store.claim(invite, accept_id):
            raise _not_found()
        try:
            membership = await self._directory.set_role(org.org_id, user_id, invite.role)
        except Exception:
            await self._store.release(invite, accept_id)
            raise
        await self._store.remove(org.org_id, invite.invite_id)
        self._record("accepted", invite, user_id)
        return org, membership

    async def _existing(self, ctx: OrgContext, invite_id: str) -> Invite:
        """Read an invite of the caller's org that the caller may handle.

        Args:
            ctx: The caller's org context.
            invite_id: The invite.

        Returns:
            The invite.

        Raises:
            InviteNotFoundError: When the org has no such pending invite.
            Forbidden: When the caller may not grant the invite's role.
        """
        invite = await self._store.get(ctx.org_id, invite_id)
        if invite is None:
            raise _not_found()
        assert_may_offer(ctx, invite.role)
        return invite

    async def _assert_addressee(self, user_id: str, invite: Invite) -> None:
        """Refuse a signed-in user the invite was not sent to.

        Args:
            user_id: The signed-in user.
            invite: The invite.

        Raises:
            InviteEmailNotVerifiedError: When the user has no verified address.
            InviteWrongAccountError: When the user's address is not the invited one.
        """
        address = await asyncio.to_thread(self._verified_email, user_id)
        if address is None:
            msg = "The signed-in account has no verified address."
            raise InviteEmailNotVerifiedError(msg)
        if normalise_email(address) != invite.email:
            msg = "The invite was sent to another address."
            raise InviteWrongAccountError(msg)

    async def _assert_seat_to_offer(self, org_id: OrgId, invites: Sequence[Invite], now: datetime) -> None:
        """Refuse another invite when members and unexpired invites already fill the org's seats.

        Args:
            org_id: The org.
            invites: The org's other pending invites.
            now: The current time.

        Raises:
            SeatLimitReachedError: When no seat is free.
        """
        members = await self._directory.list_members(org_id)
        await self._assert_seats(org_id, len(members) + sum(not invite.expired(now) for invite in invites))

    async def _assert_seats(self, org_id: OrgId, taken: int) -> None:
        """Refuse another member when the org's seats are taken.

        Args:
            org_id: The org.
            taken: How many seats are taken.

        Raises:
            SeatLimitReachedError: When no seat is free.
        """
        limit = await self._seat_limit(org_id)
        if limit is not None and taken >= limit:
            msg = "The org has no free seat."
            raise SeatLimitReachedError(msg)

    async def _send(self, ctx: OrgContext, invite: Invite, token: InviteToken, action: str) -> SentInvite:
        """Mail an invite and record that it was sent.

        Args:
            ctx: The caller's org context.
            invite: The stored invite.
            token: The invite's token, which leaves the process only in the mail.
            action: What happened to the invite, for the log.

        Returns:
            The invite, and whether its mail went.
        """
        sent = await asyncio.to_thread(self._mail, ctx.org, invite, token.encode())
        self._record(action, invite, ctx.user_id)
        return SentInvite(invite=invite, email_sent=sent)

    @staticmethod
    def _record(action: str, invite: Invite, actor: str, *, during_accept: bool = False) -> None:
        """Log what happened to an invite, without its address or token.

        Args:
            action: What happened.
            invite: The invite.
            actor: The user who did it.
            during_accept: Whether it landed while an accept was adding the member.
        """
        _log.info(
            "Recorded an invite event.",
            extra={
                "action": f"invite.{action}",
                "org_id": invite.org_id,
                "invite_id": invite.invite_id,
                "role": invite.role,
                "actor": actor,
                "during_accept": during_accept,
            },
        )


def _already_member() -> AlreadyMemberError:
    """Build the refusal for a user who already belongs to the org.

    Returns:
        The error.
    """
    return AlreadyMemberError("The user already belongs to this org.")
