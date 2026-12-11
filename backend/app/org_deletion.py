"""Deleting an org: ``DELETE /v1/orgs/{org_id}``, the call `@webbpulse/tenancy`'s ``deleteOrg`` makes.

The route runs the shared `webbpulse.tenancy.lifecycle.delete_org`: the org goes ``deleting``,
which hides it from every org-scoped route, its KEK is shredded, it goes ``deleted``, the
deletion is audited, and `OrgEraser` hard-deletes its items, keys and snapshots. The answer is
the receipt ``parseOrgDeletionReceipt`` validates. The route needs ``org:delete``, which only
an owner holds.

The route is registered only when the app has a keyring, since there is no shred without one.
"""

from collections.abc import Mapping
from datetime import datetime
from typing import Annotated, Final

import boto3
from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel
from webbpulse.dynamodb import Repository
from webbpulse.logging import get_logger
from webbpulse.tenancy.core import OrgContext, OrgId
from webbpulse.tenancy.crypto import PooledKeyProvider, TenantKeyring
from webbpulse.tenancy.fastapi import require_org_permission
from webbpulse.tenancy.lifecycle import delete_org
from webbpulse.tenancy.store import DynamoKekStore, OrgDirectory

from app.config import Settings
from app.erasure import OrgEraser
from app.routes import PREFIX
from app.sdk_routes import org_directory

PRODUCT: Final = "flagvane"
"""The product name bound into every KEK's encryption context."""

KEYRING_STATE: Final = "keyring"
"""The `app.state` attribute holding the `TenantKeyring`."""

ERASER_STATE: Final = "org_eraser"
"""The `app.state` attribute holding the `OrgEraser`."""

org_deletion_router = APIRouter(prefix=PREFIX, tags=["orgs"])
"""The route deleting one org, mounted behind the org context dependency."""

_log = get_logger(__name__)


class OrgDeletionReceipt(BaseModel):
    """The body of ``DELETE /v1/orgs/{org_id}``.

    Attributes:
        org_id: The deleted org.
        shredded_at: When the org's KEK was shredded.
        unrecoverable_by: When the org's data is unrecoverable everywhere, backups included.
    """

    org_id: OrgId
    shredded_at: datetime
    unrecoverable_by: datetime


class LoggedOrgAuditSink:
    """An ``AuditSink`` that writes each org lifecycle audit event as one structured log line.

    Flagvane has no org audit log yet, so the deletion is recorded in the API's logs. The
    event carries ids, counts and timestamps only.
    """

    async def emit(
        self,
        org_id: OrgId,
        *,
        actor: str,
        action: str,
        target: str,
        detail: Mapping[str, str],
    ) -> None:
        """Log one audit event.

        Args:
            org_id: The org the event belongs to.
            actor: Who acted.
            action: What happened, such as ``org.deleted``.
            target: What was acted on.
            detail: Extra plain-text facts about the event.
        """
        _log.info(
            "Recorded an org audit event.",
            extra={"org_id": org_id, "actor": actor, "action": action, "target": target, "detail": dict(detail)},
        )


class Boto3Kms:
    """`KmsClient` over a boto3 KMS client, holding its bound calls."""

    def __init__(self) -> None:
        """Build the boto3 KMS client and bind the calls the keyring makes."""
        client = boto3.client("kms")
        self.generate_data_key_without_plaintext = client.generate_data_key_without_plaintext
        self.decrypt = client.decrypt
        self.rotate_key_on_demand = client.rotate_key_on_demand


def default_keyring(settings: Settings) -> TenantKeyring | None:
    """Build the keyring the settings describe, if they describe one.

    Args:
        settings: The service settings.

    Returns:
        A keyring over the configured key store and shared KMS key, or ``None`` when either
        is unset.
    """
    if settings.kek_store_table is None or settings.tenant_cmk_arn is None:
        return None
    provider = PooledKeyProvider(
        Boto3Kms(),
        DynamoKekStore(Repository(settings.kek_store_table)),
        product=PRODUCT,
        cmk_arn=settings.tenant_cmk_arn,
    )
    return TenantKeyring(provider, product=PRODUCT, s3_cmk_arn=settings.tenant_cmk_arn)


def org_keyring(request: Request) -> TenantKeyring:
    """Return the application's keyring.

    Args:
        request: The incoming request.

    Returns:
        The keyring held on ``app.state``.
    """
    keyring: TenantKeyring = getattr(request.app.state, KEYRING_STATE)
    return keyring


def org_eraser(request: Request) -> OrgEraser:
    """Return the application's org eraser.

    Args:
        request: The incoming request.

    Returns:
        The eraser held on ``app.state``.
    """
    eraser: OrgEraser = getattr(request.app.state, ERASER_STATE)
    return eraser


@org_deletion_router.delete(
    "",
    status_code=status.HTTP_200_OK,
    responses={
        status.HTTP_403_FORBIDDEN: {"description": "The caller's role cannot delete the org."},
        status.HTTP_404_NOT_FOUND: {"description": "No such org, or it is already being deleted."},
    },
)
async def delete_organization(
    ctx: Annotated[OrgContext, Depends(require_org_permission("org:delete"))],
    directory: Annotated[OrgDirectory, Depends(org_directory)],
    keyring: Annotated[TenantKeyring, Depends(org_keyring)],
    eraser: Annotated[OrgEraser, Depends(org_eraser)],
) -> OrgDeletionReceipt:
    """Delete the org: shred its KEK, mark it deleted and erase its data.

    Args:
        ctx: The caller's org context.
        directory: The org directory.
        keyring: The keyring holding the org's KEK.
        eraser: The eraser that hard-deletes the org's data.

    Returns:
        The deletion receipt.
    """
    receipt = await delete_org(
        ctx.org_id,
        directory=directory,
        keyring=keyring,
        purge=eraser.purge,
        audit=LoggedOrgAuditSink(),
        actor=ctx.user_id,
    )
    return OrgDeletionReceipt(
        org_id=receipt.org_id, shredded_at=receipt.shredded_at, unrecoverable_by=receipt.unrecoverable_by
    )
