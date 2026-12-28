"""The Flagvane FastAPI application: health, sign-in, orgs, members, invites, billing, management and SDK routes."""

from functools import cache
from typing import Literal

from fastapi import Depends, FastAPI
from pydantic import BaseModel
from webbpulse.billing.fastapi import require_writable
from webbpulse.billing.stripe import BillingDirectory, BillingService
from webbpulse.dynamodb import InvalidStartKey
from webbpulse.http import ErrorSpec, ExceptionMap
from webbpulse.http import create_app as create_service_app
from webbpulse.identity import DeviceGrantStores
from webbpulse.identity.api_keys import ApiKeyStore, DynamoApiKeyStore
from webbpulse.identity.email import EmailSender
from webbpulse.tenancy.core import Forbidden, LastOwnerError, MembershipConflict, SlugUnavailable
from webbpulse.tenancy.crypto import TenantKeyring
from webbpulse.tenancy.fastapi import FORBIDDEN_ERROR_CODE, org_context_dependency
from webbpulse.tenancy.store import DynamoOrgDirectory, OrgScopedRepository

from app.billing import SubscriptionCancellationError, build_billing_router, build_billing_service
from app.config import get_settings
from app.cors import RouteCorsMiddleware
from app.erasure import OrgEraser
from app.erasure_sweep import PendingErasures
from app.evaluate_routes import evaluate_router
from app.evaluation import FlagEvaluator
from app.identity import build_device_grant_stores, build_identity_router
from app.invite_routes import (
    INVITE_EXCEPTIONS,
    INVITES_STATE,
    accept_router,
    build_invite_service,
    invite_router,
)
from app.invites import InviteService
from app.me_routes import me_router
from app.member_routes import member_router
from app.org_deletion import (
    BILLING_STATE,
    ERASER_STATE,
    KEYRING_STATE,
    PENDING_ERASURES_STATE,
    default_keyring,
    deletion_context_dependency,
    org_deletion_router,
)
from app.org_routes import org_router
from app.routes import CLAIMS_STATE, SDK_KEYS_STATE, STORE_STATE, build_claims_dependency, caller_claims, router
from app.sdk_keys import SdkKeyService
from app.sdk_rate_limit import SDK_RATE_LIMITS_STATE, SdkRateLimits
from app.sdk_routes import DIRECTORY_STATE, EVALUATOR_STATE, sdk_router
from app.store import AlreadyExistsError, ArchivedError, FlagStore, NotFoundError, VersionConflictError
from app.tables import physical_repository
from app.usage import METER_STATE, EvaluationMeter, usage_counter, usage_reader

API_VERSION = "1.0.0"

EXCEPTIONS: ExceptionMap = {
    **INVITE_EXCEPTIONS,
    NotFoundError: ErrorSpec(404, error_code="not_found"),
    AlreadyExistsError: ErrorSpec(409, message="A resource with that key already exists.", error_code="already_exists"),
    VersionConflictError: ErrorSpec(
        409, message="The resource changed since it was read; re-read it and retry.", error_code="version_conflict"
    ),
    ArchivedError: ErrorSpec(409, message="The resource or its parent is archived.", error_code="archived"),
    InvalidStartKey: ErrorSpec(400, message="The cursor is not valid.", error_code="invalid_cursor"),
    SlugUnavailable: ErrorSpec(409, message="That slug is already taken.", error_code="slug_unavailable"),
    Forbidden: ErrorSpec(403, error_code=FORBIDDEN_ERROR_CODE),
    LastOwnerError: ErrorSpec(
        409, message="An org must keep at least one owner; transfer ownership first.", error_code="last_owner"
    ),
    MembershipConflict: ErrorSpec(
        409, message="The org's membership changed concurrently; retry.", error_code="membership_conflict"
    ),
    SubscriptionCancellationError: ErrorSpec(503, error_code="subscription_cancel_failed"),
}
"""How the store's refusals render."""


class Health(BaseModel):
    """Body of the health check.

    Attributes:
        status: Always ``ok`` when the process can answer.
        service: Logical service name of the answering process.
        environment: Deployment the process belongs to.
    """

    status: Literal["ok"]
    service: str
    environment: str


def create_app(  # noqa: PLR0913, PLR0917
    store: FlagStore | None = None,
    directory: BillingDirectory | None = None,
    sdk_keys: ApiKeyStore | None = None,
    billing: BillingService | None = None,
    device_grant_stores: DeviceGrantStores | None = None,
    keyring: TenantKeyring | None = None,
    eraser: OrgEraser | None = None,
    invites: InviteService | None = None,
    email_sender: EmailSender | None = None,
) -> FastAPI:
    """Build the Flagvane API application.

    Args:
        store: The flag store, defaulting to one over the configured flags table.
        directory: The org directory, defaulting to one over the configured directory table.
        sdk_keys: The SDK key store, defaulting to one over the configured SDK keys table.
        billing: The billing service behind the org billing routes and the Stripe webhook, defaulting
            to one over the directory whose Stripe gateway is built on first use from the Stripe
            parameters in SSM, whose summary reads this month's evaluations from the flags table.
        device_grant_stores: The device grant's stores, defaulting to ones over the identity
            tables while the identity routes and device login are both on. With stores, the
            management API honours a ``flagvane login`` token while its grant is live; without,
            it refuses every device token.
        keyring: The keyring holding each org's KEK, defaulting to one over the configured key
            store and shared KMS key. With neither, ``DELETE /v1/orgs/{org_id}`` is not registered.
        eraser: What erases a deleted org's data, defaulting to one over the configured tables,
            snapshot bucket and distribution.
        invites: The invite service, defaulting to one keeping invites in the flags table, reading
            seats from the billing service, and mailing through the identity mail path.
        email_sender: What sends the identity routes' mail, defaulting to SES when the
            ``IDENTITY_*`` environment names a from address.

    Returns:
        The application with every route registered and its OpenAPI document at ``/openapi.json``.
        The identity routes are registered only when ``identity_enabled`` is set.
        The org deletion route is registered only when there is a keyring.
        ``GET /v1/config`` and ``POST /v1/evaluate`` answer CORS from any origin; every other
        route only from ``cors_allow_origins``.

    Raises:
        pydantic.ValidationError: When identity is enabled and the ``IDENTITY_*`` environment is incomplete.
    """
    settings = get_settings()
    flags = physical_repository(settings.flags_table)
    resolved_store = store or FlagStore(OrgScopedRepository(flags))
    resolved_directory = directory or DynamoOrgDirectory(physical_repository(settings.directory_table), flags)
    application = create_service_app(
        [],
        title="Flagvane API",
        version=API_VERSION,
        service_name=settings.service_name,
        settings=settings,
        cors_allow_origins=(),
        include_health=False,
        instrument=False,
        error_codes=True,
        validation_details=True,
        dynamodb_error_handlers=True,
        exception_map=EXCEPTIONS,
        docs_url=None,
        redoc_url=None,
    )
    application.add_middleware(RouteCorsMiddleware, console_origins=settings.cors_allow_origins)
    setattr(application.state, STORE_STATE, resolved_store)
    resolved_keys = sdk_keys or DynamoApiKeyStore(physical_repository(settings.sdk_keys_table))
    setattr(application.state, SDK_KEYS_STATE, SdkKeyService(resolved_keys, resolved_store))
    setattr(application.state, DIRECTORY_STATE, resolved_directory)
    setattr(application.state, EVALUATOR_STATE, FlagEvaluator(resolved_store))
    setattr(application.state, SDK_RATE_LIMITS_STATE, SdkRateLimits.from_settings(settings))
    resolved_device_stores = device_grant_stores or build_device_grant_stores(settings)
    device_grants = resolved_device_stores.grants if resolved_device_stores is not None else None
    setattr(application.state, CLAIMS_STATE, build_claims_dependency(device_grants))
    resolved_keyring = keyring or default_keyring(settings)
    setattr(application.state, KEYRING_STATE, resolved_keyring)
    setattr(application.state, ERASER_STATE, eraser or OrgEraser.from_settings(settings))
    setattr(application.state, PENDING_ERASURES_STATE, PendingErasures(flags))
    counter = usage_counter(flags)
    setattr(application.state, METER_STATE, EvaluationMeter(counter))

    @application.get("/health", tags=["health"])
    def health() -> Health:
        """Answer the deploy smoke, the readiness check and the warm ping.

        Returns:
            The health body naming the service and its environment.
        """
        return Health(status="ok", service=settings.service_name, environment=settings.environment)

    resolved_billing = billing or build_billing_service(settings, resolved_directory, usage_reader(counter))
    setattr(application.state, BILLING_STATE, resolved_billing)
    resolved_invites = invites or build_invite_service(settings, resolved_directory, resolved_billing, flags)
    setattr(application.state, INVITES_STATE, resolved_invites)
    shared_context = org_context_dependency(resolved_directory, claims_dependency=caller_claims)
    org_context = Depends(shared_context)
    writable_context = Depends(require_writable(resolved_billing, context_dependency=shared_context))
    application.include_router(router, dependencies=[writable_context])
    application.include_router(build_billing_router(resolved_billing, settings))
    application.include_router(evaluate_router, dependencies=[org_context])
    application.include_router(member_router, dependencies=[org_context])
    application.include_router(invite_router, dependencies=[org_context])
    application.include_router(accept_router)
    if resolved_keyring is not None:
        deletion_context = Depends(deletion_context_dependency(resolved_directory, claims_dependency=caller_claims))
        application.include_router(org_deletion_router, dependencies=[deletion_context])
    application.include_router(sdk_router)
    application.include_router(me_router)
    application.include_router(org_router)
    if settings.identity_enabled:
        application.include_router(
            build_identity_router(settings, device_grant_stores=resolved_device_stores, email_sender=email_sender)
        )
    return application


@cache
def default_app() -> FastAPI:
    """Build the process's application once, on first use rather than at import.

    Returns:
        The application ``create_app`` builds from the environment.
    """
    return create_app()


def __getattr__(name: str) -> FastAPI:
    """Answer ``app`` with the default application, so ``uvicorn app.main:app`` still serves it.

    Importing this module builds nothing; the Lambda entrypoint builds its application once.

    Args:
        name: The module attribute asked for.

    Returns:
        The default application when ``name`` is ``app``.

    Raises:
        AttributeError: For any other name.
    """
    if name == "app":
        return default_app()
    msg = f"module {__name__!r} has no attribute {name!r}"
    raise AttributeError(msg)
