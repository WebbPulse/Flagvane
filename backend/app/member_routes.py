"""An org's members: list them with their roles, change a role, remove a member, or leave.

``GET /v1/orgs/{org_id}/members`` needs ``members:read``, which every shared role grants.
``PATCH`` and ``DELETE`` on ``/v1/orgs/{org_id}/members/{user_id}`` need ``members:manage``,
which only owners and admins hold, and only an owner may grant the owner role or change or
remove an owner, so an admin can never raise themselves or anyone else above admin.
``DELETE /v1/orgs/{org_id}/membership`` lets any member leave, even while the org is suspended.

Every write goes through the shared tenancy directory, which refuses a change that would leave
the org without an owner and bumps the org's membership version in the same transaction. The
org context is resolved from the directory on every request, so a removed member loses access
on their very next call, whatever token they still hold.
"""

from datetime import datetime
from typing import Annotated, Final

from fastapi import APIRouter, Depends, Path, Response, status
from pydantic import BaseModel, ConfigDict
from webbpulse.tenancy.core import Forbidden, Membership, OrgContext, OrgPermission, OrgRole
from webbpulse.tenancy.fastapi import require_org_permission
from webbpulse.tenancy.store import OrgDirectory

from app.routes import PREFIX
from app.sdk_routes import org_directory
from app.store import NotFoundError

OWNER_ROLE: Final[OrgRole] = "owner"
"""The role only an owner may grant, change or take away."""

MANAGE_PERMISSION: Final[OrgPermission] = "members:manage"
"""The shared permission changing or removing another member needs."""

member_router = APIRouter(prefix=PREFIX, tags=["members"])
"""The routes over one org's memberships, mounted behind the shared org context."""

MemberReader = Annotated[OrgContext, Depends(require_org_permission("members:read"))]
"""A caller whose role may list the org's members."""

MemberManager = Annotated[OrgContext, Depends(require_org_permission(MANAGE_PERMISSION))]
"""A caller whose role may change or remove the org's members."""

Leaver = Annotated[OrgContext, Depends(require_org_permission("org:read"))]
"""Any member of the org, the only thing leaving it needs."""

Directory = Annotated[OrgDirectory, Depends(org_directory)]
"""The org directory the memberships live in."""

TargetUser = Annotated[str, Path(min_length=1, max_length=256)]
"""The user id of the member a route acts on."""


class OrgMember(BaseModel):
    """One member of the org and their role.

    Attributes:
        user_id: The member's user id, the identity provider's subject.
        role: The member's role in the org.
        created_at: When the member joined the org.
    """

    model_config = ConfigDict(frozen=True)

    user_id: str
    role: OrgRole
    created_at: datetime


class MemberRoleChange(BaseModel):
    """The body of ``PATCH /v1/orgs/{org_id}/members/{user_id}``.

    Attributes:
        role: The member's new role.
    """

    model_config = ConfigDict(extra="forbid", strict=True)

    role: OrgRole


def org_member(membership: Membership) -> OrgMember:
    """Render a membership on the wire.

    Args:
        membership: The membership.

    Returns:
        The member's user id, role and join time.
    """
    return OrgMember(user_id=membership.user_id, role=membership.role, created_at=membership.created_at)


def assert_may_manage(ctx: OrgContext, target: Membership, new_role: OrgRole | None = None) -> None:
    """Refuse a change an admin may not make: granting the owner role, or touching an owner.

    Args:
        ctx: The caller's org context, already holding ``members:manage``.
        target: The membership being changed or removed.
        new_role: The role being granted, or ``None`` for a removal.

    Raises:
        Forbidden: When the caller is not an owner and the target is an owner or would become one.
    """
    if ctx.role == OWNER_ROLE:
        return
    if OWNER_ROLE in {target.role, new_role}:
        raise Forbidden(MANAGE_PERMISSION)


async def existing_member(directory: OrgDirectory, ctx: OrgContext, user_id: str) -> Membership:
    """Read a member of the caller's org.

    Args:
        directory: The org directory.
        ctx: The caller's org context.
        user_id: The member's user id.

    Returns:
        The membership.

    Raises:
        NotFoundError: When the user is not a member of the caller's org, including when they
            belong only to another org.
    """
    membership = await directory.get_membership(ctx.org_id, user_id)
    if membership is None:
        msg = "No such member in this org."
        raise NotFoundError(msg)
    return membership


@member_router.get("/members")
async def list_members(ctx: MemberReader, directory: Directory) -> list[OrgMember]:
    """List the org's members, oldest membership first.

    Args:
        ctx: The caller's org context.
        directory: The org directory.

    Returns:
        Every member of the org with their role.
    """
    members = await directory.list_members(ctx.org_id)
    return [org_member(member) for member in sorted(members, key=lambda member: (member.created_at, member.user_id))]


@member_router.patch(
    "/members/{user_id}",
    responses={
        status.HTTP_403_FORBIDDEN: {"description": "The caller may not grant this role or change this member."},
        status.HTTP_404_NOT_FOUND: {"description": "The user is not a member of this org."},
        status.HTTP_409_CONFLICT: {"description": "The change would leave no owner, or raced another change."},
    },
)
async def change_member_role(
    ctx: MemberManager,
    directory: Directory,
    user_id: TargetUser,
    body: MemberRoleChange,
) -> OrgMember:
    """Change a member's role.

    Args:
        ctx: The caller's org context.
        directory: The org directory.
        user_id: The member whose role changes.
        body: The new role.

    Returns:
        The member with their new role.

    Raises:
        NotFoundError: When the user is not a member of the org.
        Forbidden: When a non-owner grants the owner role or changes an owner.
        webbpulse.tenancy.core.LastOwnerError: When the change would demote the last owner.
        webbpulse.tenancy.core.MembershipConflict: When another membership change landed first.
    """
    target = await existing_member(directory, ctx, user_id)
    assert_may_manage(ctx, target, body.role)
    if target.role == body.role:
        return org_member(target)
    return org_member(await directory.set_role(ctx.org_id, user_id, body.role))


@member_router.delete(
    "/members/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    responses={
        status.HTTP_403_FORBIDDEN: {"description": "The caller may not remove this member."},
        status.HTTP_404_NOT_FOUND: {"description": "The user is not a member of this org."},
        status.HTTP_409_CONFLICT: {"description": "The member is the last owner, or the change raced another."},
    },
)
async def remove_member(ctx: MemberManager, directory: Directory, user_id: TargetUser) -> None:
    """Remove a member from the org.

    Args:
        ctx: The caller's org context.
        directory: The org directory.
        user_id: The member to remove.

    Raises:
        NotFoundError: When the user is not a member of the org.
        Forbidden: When a non-owner removes an owner.
        webbpulse.tenancy.core.LastOwnerError: When the member is the last owner.
        webbpulse.tenancy.core.MembershipConflict: When another membership change landed first.
    """
    target = await existing_member(directory, ctx, user_id)
    assert_may_manage(ctx, target)
    await directory.remove_member(ctx.org_id, user_id)


@member_router.delete(
    "/membership",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    responses={status.HTTP_409_CONFLICT: {"description": "The caller is the last owner, or the change raced another."}},
)
async def leave_org(ctx: Leaver, directory: Directory) -> None:
    """Leave the org as the caller.

    Args:
        ctx: The caller's org context.
        directory: The org directory.

    Raises:
        webbpulse.tenancy.core.LastOwnerError: When the caller is the last owner.
        webbpulse.tenancy.core.MembershipConflict: When another membership change landed first.
    """
    await directory.remove_member(ctx.org_id, ctx.user_id)
