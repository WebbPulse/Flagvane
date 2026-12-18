"""Creating an org: ``POST /v1/orgs``, the first thing a new user does in the console.

The org is written through the shared tenancy directory's ``create_org``, which claims the slug
and makes the caller the org's only owner in one transaction. When the app has a keyring, the
org's KEK is then provisioned and its version recorded on the org, so every org created has a key
to shred on deletion. The answer is the same summary ``GET /me/orgs`` lists, so the console can
open the new org straight away.
"""

from typing import Annotated, Final

from fastapi import APIRouter, Depends, status
from pydantic import AfterValidator, BaseModel, ConfigDict
from webbpulse.tenancy.core import Membership, OrgRole, validate_slug
from webbpulse.tenancy.crypto import TenantKeyring
from webbpulse.tenancy.lifecycle import provision_org_key
from webbpulse.tenancy.store import OrgDirectory

from app.me_routes import OrgSummary, caller_subject, org_summary
from app.models import Name
from app.org_deletion import optional_org_keyring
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
    keyring: Annotated[TenantKeyring | None, Depends(optional_org_keyring)],
) -> OrgSummary:
    """Create an org, make the caller its owner and provision its KEK.

    Args:
        body: The new org's name and slug.
        subject: The caller's user id.
        directory: The org directory.
        keyring: The keyring the org's KEK is provisioned in, or ``None`` when the app has none.

    Returns:
        The new org's summary, with the caller's owner role.

    Raises:
        webbpulse.tenancy.core.SlugUnavailable: When any org has ever held the slug.
        botocore.exceptions.ClientError: When KMS or the key store refuses the KEK; the org stays
            created, and the idempotent ``ensure_org_key`` provisions its KEK on first use.
    """
    org = await directory.create_org(slug=body.slug, name=body.name, owner_user_id=subject)
    if keyring is not None:
        await provision_org_key(org.org_id, directory=directory, keyring=keyring)
    owner = Membership(org_id=org.org_id, user_id=subject, role=CREATOR_ROLE, created_at=org.created_at)
    return org_summary(org, owner)
