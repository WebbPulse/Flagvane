"""The signed-in user's own routes: ``GET /me/orgs``, the org list the console starts from.

The body is the shared tenancy contract `@webbpulse/tenancy`'s ``fetchMyOrgs`` validates: one
snake case summary per org the caller belongs to, with their role there.
"""

import asyncio
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict
from webbpulse.identity.claims import AuthorizerClaims
from webbpulse.tenancy.core import Membership, Org, OrgId, OrgRole, OrgStatus
from webbpulse.tenancy.store import OrgDirectory

from app.routes import caller_claims
from app.sdk_routes import org_directory

me_router = APIRouter(prefix="/me", tags=["me"])
"""The signed-in user's routes."""


class OrgSummary(BaseModel):
    """One org the signed-in user belongs to, and their role in it.

    Attributes:
        org_id: The org's ULID.
        slug: The org's immutable URL slug.
        name: The org's display name.
        status: Where the org is in its lifecycle.
        role: The caller's role in the org.
    """

    model_config = ConfigDict(frozen=True)

    org_id: OrgId
    slug: str
    name: str
    status: OrgStatus
    role: OrgRole


def org_summary(org: Org, membership: Membership) -> OrgSummary:
    """Combine an org and the caller's membership into the wire summary.

    Args:
        org: The org.
        membership: The caller's membership in it.

    Returns:
        The summary.
    """
    return OrgSummary(org_id=org.org_id, slug=org.slug, name=org.name, status=org.status, role=membership.role)


def caller_subject(claims: Annotated[AuthorizerClaims, Depends(caller_claims)]) -> str:
    """Read the signed-in user's id from their verified claims.

    Args:
        claims: The caller's verified claims.

    Returns:
        The ``sub`` claim.

    Raises:
        HTTPException: 401 when the claims name no subject.
    """
    subject = claims.get("sub")
    if not isinstance(subject, str) or not subject:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="No verified session.")
    return subject


@me_router.get("/orgs", responses={status.HTTP_401_UNAUTHORIZED: {"description": "No verified session."}})
async def list_my_orgs(
    subject: Annotated[str, Depends(caller_subject)],
    directory: Annotated[OrgDirectory, Depends(org_directory)],
) -> list[OrgSummary]:
    """List the orgs the caller belongs to, oldest membership first.

    An org that was deleted out from under a membership is left out rather than failing the list.

    Args:
        subject: The caller's user id.
        directory: The org directory.

    Returns:
        One summary per org the caller belongs to.
    """
    memberships = sorted(await directory.orgs_for_user(subject), key=lambda membership: membership.created_at)
    orgs = await asyncio.gather(*(directory.get_org(membership.org_id) for membership in memberships))
    return [
        org_summary(org, membership)
        for org, membership in zip(orgs, memberships, strict=True)
        if org is not None and org.status != "deleted"
    ]
