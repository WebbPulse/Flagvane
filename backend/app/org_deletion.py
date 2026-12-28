"""Deleting an org: ``DELETE /v1/orgs/{org_id}``, the call `@webbpulse/tenancy`'s ``deleteOrg`` makes.

The route first cancels the org's Stripe subscriptions, and answers 503 with the org untouched
when that cannot be confirmed, so no known subscription outlives it. It then puts the org on the
pending-erasure list, so `app.erasure_sweep` retries a purge that failed and confirms one that
succeeded, and runs the shared `webbpulse.tenancy.lifecycle.delete_org`: the org goes ``deleting``,
which hides it from every org-scoped route, its KEK is shredded, it goes ``deleted``, the deletion
is audited, and `OrgEraser` hard-deletes its items, keys and snapshots. The answer is the receipt
``parseOrgDeletionReceipt`` validates. The route needs ``org:delete``, which only an owner holds.

The route is registered only when the app has a keyring, since there is no shred without one.

It resolves its org context through `deletion_context_dependency`, not the management write
guard, so an owner can delete an org whose subscription lapsed or that billing suspended.
"""

import asyncio
from collections.abc import Awaitable, Callable, Mapping
from datetime import datetime
from typing import Annotated, Final

import boto3
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from webbpulse.billing.stripe import BillingService
from webbpulse.identity.claims import AuthorizerClaims
from webbpulse.logging import get_logger
from webbpulse.tenancy.core import OrgContext, OrgId, parse_org_id
from webbpulse.tenancy.crypto import PooledKeyProvider, TenantKeyring
from webbpulse.tenancy.fastapi import (
    ORG_CONTEXT_STATE,
    is_suspension_refusal,
    org_context_dependency,
    require_org_permission,
)
from webbpulse.tenancy.lifecycle import delete_org
from webbpulse.tenancy.store import DynamoKekStore, OrgDirectory

from app.billing import cancel_org_subscriptions
from app.config import Settings
from app.erasure import OrgEraser
from app.erasure_sweep import PendingErasures
from app.routes import PREFIX
from app.sdk_routes import org_directory
from app.tables import physical_repository

PRODUCT: Final = "flagvane"
"""The product name bound into every KEK's encryption context."""

KEYRING_STATE: Final = "keyring"
"""The `app.state` attribute holding the `TenantKeyring`."""

ERASER_STATE: Final = "org_eraser"
"""The `app.state` attribute holding the `OrgEraser`."""

PENDING_ERASURES_STATE: Final = "pending_erasures"
"""The `app.state` attribute holding the `PendingErasures` list."""

BILLING_STATE: Final = "billing"
"""The `app.state` attribute holding the `BillingService`."""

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


def deletion_context_dependency(
    directory: OrgDirectory,
    *,
    claims_dependency: Callable[..., Awaitable[AuthorizerClaims]],
) -> Callable[..., Awaitable[OrgContext]]:
    """Build the org context dependency for deleting an org, which a suspended org does not block.

    It runs the shared `org_context_dependency` unchanged, so every 401 and 404 it gives stays.
    The shared dependency refuses any write to a suspended org, after it has found the org and
    the caller's membership: 402 ``billing_lapsed`` for a billing suspension, 403
    ``org_suspended`` for any other. That refusal alone is lifted here, so the org's owner can
    still delete an org billing suspended. Role checks are left to
    `require_org_permission`.

    Args:
        directory: The org directory.
        claims_dependency: The dependency producing the caller's verified claims.

    Returns:
        An ``async def`` dependency returning the `OrgContext` and storing it on the request as
        the shared dependency does.
    """
    shared = org_context_dependency(directory, claims_dependency=claims_dependency)

    async def dependency(
        request: Request,
        claims: Annotated[AuthorizerClaims, Depends(claims_dependency)],
    ) -> OrgContext:
        """Resolve the org context, letting a member through to a suspended org's deletion.

        Raises:
            HTTPException: Every refusal of the shared dependency except a suspension's.
        """
        try:
            return await shared(request, claims)
        except HTTPException as exc:
            if not is_suspension_refusal(exc):
                raise
            org_id = parse_org_id(str(request.path_params["org_id"]))
            org = await directory.get_org(org_id)
            membership = await directory.get_membership(org_id, str(claims.get("sub", "")))
            if org is None or org.status != "suspended" or membership is None:
                raise
            ctx = OrgContext(org=org, user_id=membership.user_id, role=membership.role)
            setattr(request.state, ORG_CONTEXT_STATE, ctx)
            return ctx

    dependency.__name__ = "deletion_org_context"
    return dependency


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
        DynamoKekStore(physical_repository(settings.kek_store_table)),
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


def optional_org_keyring(request: Request) -> TenantKeyring | None:
    """Return the application's keyring, if it has one.

    Args:
        request: The incoming request.

    Returns:
        The keyring held on ``app.state``, or ``None`` when the app was built without one.
    """
    keyring: TenantKeyring | None = getattr(request.app.state, KEYRING_STATE, None)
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


def pending_erasures(request: Request) -> PendingErasures:
    """Return the application's pending-erasure list.

    Args:
        request: The incoming request.

    Returns:
        The list held on ``app.state``.
    """
    pending: PendingErasures = getattr(request.app.state, PENDING_ERASURES_STATE)
    return pending


def billing_service(request: Request) -> BillingService:
    """Return the application's billing service.

    Args:
        request: The incoming request.

    Returns:
        The service held on ``app.state``.
    """
    service: BillingService = getattr(request.app.state, BILLING_STATE)
    return service


@org_deletion_router.delete(
    "",
    status_code=status.HTTP_200_OK,
    responses={
        status.HTTP_403_FORBIDDEN: {"description": "The caller's role cannot delete the org."},
        status.HTTP_404_NOT_FOUND: {"description": "No such org, or it is already being deleted."},
        status.HTTP_503_SERVICE_UNAVAILABLE: {
            "description": "The org's subscription could not be cancelled, so nothing was deleted; retry."
        },
    },
)
async def delete_organization(  # noqa: PLR0913, PLR0917
    ctx: Annotated[OrgContext, Depends(require_org_permission("org:delete"))],
    directory: Annotated[OrgDirectory, Depends(org_directory)],
    keyring: Annotated[TenantKeyring, Depends(org_keyring)],
    eraser: Annotated[OrgEraser, Depends(org_eraser)],
    pending: Annotated[PendingErasures, Depends(pending_erasures)],
    billing: Annotated[BillingService, Depends(billing_service)],
) -> OrgDeletionReceipt:
    """Delete the org: cancel its subscriptions, list it for erasure, shred its KEK, mark it deleted and erase its data.

    Args:
        ctx: The caller's org context.
        directory: The org directory.
        keyring: The keyring holding the org's KEK.
        eraser: The eraser that hard-deletes the org's data.
        pending: The pending-erasure list the daily sweep settles.
        billing: The billing service whose Stripe gateway cancels the org's subscriptions.

    Returns:
        The deletion receipt.

    Raises:
        SubscriptionCancellationError: When the org's subscriptions could not be confirmed
            cancelled, rendered as 503 ``subscription_cancel_failed``. Nothing was deleted.
    """
    await cancel_org_subscriptions(billing, ctx.org, actor=ctx.user_id)
    await asyncio.to_thread(pending.mark, ctx.org_id)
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
