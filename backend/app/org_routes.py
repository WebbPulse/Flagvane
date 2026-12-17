"""Creating an org: ``POST /v1/orgs``, the first thing a new user does in the console.

The org is written through the shared tenancy directory's ``create_org``, which claims the slug
and makes the caller the org's only owner in one transaction. The answer is the same summary
``GET /me/orgs`` lists, so the console can open the new org straight away.
"""

from typing import Annotated, Final

from fastapi import APIRouter, Depends, status
from pydantic import AfterValidator, BaseModel, ConfigDict
from webbpulse.tenancy.core import Membership, OrgRole, validate_slug
from webbpulse.tenancy.store import OrgDirectory

from app.me_routes import OrgSummary, caller_subject, org_summary
from app.models import Name
from app.sdk_routes import org_directory

CREATOR_ROLE: Final[OrgRole] = "owner"
"""The role the creating user holds in the new org."""

org_router = APIRouter(prefix="/v1/orgs", tags=["orgs"])
"""The routes over the org collection, outside any one org's scope."""

Slug = Annotated[str, AfterValidator(validate_slug)]
"""An org slug: 3 to 40 lowercase letters, digits and inner hyphens."""


class OrgCreate(BaseModel):
    """The body of ``POST /v1/orgs``.

    Attributes:
        name: The org's display name.
        slug: The org's immutable URL slug, never reused once claimed.
    """

    model_config = ConfigDict(extra="forbid", strict=True)

    name: Name
    slug: Slug


@org_router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    responses={
        status.HTTP_401_UNAUTHORIZED: {"description": "No verified session."},
        status.HTTP_409_CONFLICT: {"description": "The slug is held by another org, live or deleted."},
    },
)
async def create_org(
    body: OrgCreate,
    subject: Annotated[str, Depends(caller_subject)],
    directory: Annotated[OrgDirectory, Depends(org_directory)],
) -> OrgSummary:
    """Create an org and make the caller its owner.

    Args:
        body: The new org's name and slug.
        subject: The caller's user id.
        directory: The org directory.

    Returns:
        The new org's summary, with the caller's owner role.

    Raises:
        webbpulse.tenancy.core.SlugUnavailable: When any org has ever held the slug.
    """
    org = await directory.create_org(slug=body.slug, name=body.name, owner_user_id=subject)
    owner = Membership(org_id=org.org_id, user_id=subject, role=CREATOR_ROLE, created_at=org.created_at)
    return org_summary(org, owner)
