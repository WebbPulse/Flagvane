"""Stripe billing for Flagvane orgs: the plan catalogue, the org billing routes and the Stripe webhook.

``GET /v1/orgs/{org_id}/billing`` answers the org's plan as the shared ``BillingSummary``, read
from the directory table alone, so it works before Stripe is configured. ``POST
/v1/orgs/{org_id}/billing/checkout-session`` and ``POST /v1/orgs/{org_id}/billing/portal-session``
answer a Stripe-hosted page to send the browser to. All three sit under ``/v1/orgs``, behind the
HTTP API's JWT authorizer, and declare ``billing:read`` or ``billing:manage``. Checkout and the
portal answer 503 ``billing_unavailable`` until both the Stripe parameters and an https console URL
are configured.

The webhook is the shared ``webbpulse.billing.stripe.BillingService``: it verifies the
``Stripe-Signature`` header against the endpoint's signing secret, claims the event id in the
directory table so a redelivery is applied once, re-fetches the subscription from Stripe and
writes the org's billing state. The route is public on the HTTP API, since Stripe sends no
identity token; the signature is its only credential.

The Stripe API key and the signing secret are read from the SSM SecureString parameters named by
``STRIPE_API_KEY_PARAMETER`` and ``STRIPE_WEBHOOK_SECRET_PARAMETER``, on the first delivery rather
than at import, so the API starts before billing is configured and answers 503 until it is.
"""

import asyncio
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Annotated, Final

from botocore.exceptions import BotoCoreError, ClientError
from fastapi import APIRouter, Depends, Header, Request, status
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from webbpulse.billing.core import (
    BillingState,
    BillingSummary,
    Limit,
    Plan,
    PlanCatalogue,
    UnknownPlan,
    billing_summary,
)
from webbpulse.billing.fastapi import BillingUrls, SessionUrl
from webbpulse.billing.stripe import (
    AlreadySubscribed,
    BillingService,
    FreePlanCheckout,
    NoStripeCustomer,
    PriceUnavailable,
    WebhookOutcome,
    load_billing_stripe_settings,
)
from webbpulse.dynamodb import Repository
from webbpulse.http import ErrorSpec, ExceptionMap
from webbpulse.integrations.stripe import StripeGateway, StripeNotConfigured, StripeSignatureError
from webbpulse.logging import get_logger
from webbpulse.tenancy.core import OrgContext, OrgId
from webbpulse.tenancy.fastapi import require_org_permission
from webbpulse.tenancy.store import DynamoOrgDirectory, DynamoWebhookEventStore, OrgDirectory

from app.config import Settings, get_settings
from app.sdk_routes import org_directory

PRODUCT: Final = "flag"
"""The product key Stripe objects carry in ``metadata.product``, as the stripe-billing module tags them."""

EVALUATIONS_METER: Final = "flag.evaluations"
"""The meter a plan's evaluation allowance is set on."""

FREE_LOOKUP_KEY: Final = "flag_free_monthly"
"""The free plan's price lookup key."""

PRO_LOOKUP_KEY: Final = "flag_pro_monthly"
"""The Pro plan's licensed price lookup key."""

PRO_EVALUATIONS_LOOKUP_KEY: Final = "flag_pro_evaluations"
"""The Pro plan's metered price lookup key, billed through the ``flag_evaluations`` meter."""

FREE_EVALUATIONS_PER_MONTH: Final = 1_000_000
"""Evaluations the free plan allows a month, matching ``stripe_pricing.free_evaluations_per_month``."""

PRO_INCLUDED_EVALUATIONS: Final = 10_000_000
"""Evaluations Pro includes a month, matching ``stripe_pricing.pro_included_evaluations``."""

CATALOGUE: Final = PlanCatalogue(
    product=PRODUCT,
    plans=(
        Plan(
            lookup_key=FREE_LOOKUP_KEY,
            product=PRODUCT,
            name="Free",
            is_free=True,
            trial_days=0,
            limits=(Limit(meter=EVALUATIONS_METER, kind="hard", included=FREE_EVALUATIONS_PER_MONTH),),
        ),
        Plan(
            lookup_key=PRO_LOOKUP_KEY,
            product=PRODUCT,
            name="Pro",
            trial_days=0,
            limits=(Limit(meter=EVALUATIONS_METER, kind="overage", included=PRO_INCLUDED_EVALUATIONS),),
            metered_lookup_keys=(PRO_EVALUATIONS_LOOKUP_KEY,),
        ),
    ),
    free_plan=FREE_LOOKUP_KEY,
)
"""Flagvane's plans, keyed by the lookup keys ``terraform/stripe.tf`` gives the Stripe prices."""

BILLING_STATE: Final = "billing"
"""The ``app.state`` attribute holding the `LazyBillingService`."""

WEBHOOK_PATH: Final = "/billing/stripe/webhook"
"""The shared route the stripe-billing module registers the webhook endpoint at."""

ORG_BILLING_PREFIX: Final = "/v1/orgs/{org_id}/billing"
"""The path the org billing routes live under, inside the JWT-authorized ``/v1/orgs`` tree."""

CONSOLE_BILLING_PATH: Final = "/orgs/{org_id}/billing"
"""The console page Checkout and the portal send the customer back to."""

CHECKOUT_PARAM: Final = "checkout"
"""The query parameter telling the console's billing page how Checkout ended."""

PRO_QUANTITY: Final = 1
"""Pro is priced per org, so every Checkout buys exactly one."""

BILLING_EXCEPTIONS: ExceptionMap = {
    StripeSignatureError: ErrorSpec(
        400, message="The webhook signature did not verify.", error_code="invalid_signature"
    ),
    StripeNotConfigured: ErrorSpec(503, message="Billing is not configured.", error_code="billing_unavailable"),
    PriceUnavailable: ErrorSpec(503, message="Billing is not configured.", error_code="billing_unavailable"),
    UnknownPlan: ErrorSpec(422, message="That plan cannot be bought.", error_code="invalid_plan"),
    FreePlanCheckout: ErrorSpec(422, message="That plan cannot be bought.", error_code="invalid_plan"),
    AlreadySubscribed: ErrorSpec(
        409,
        message="The organization already has a subscription; change it in the billing portal.",
        error_code="billing_conflict",
    ),
    NoStripeCustomer: ErrorSpec(
        409, message="The organization has no billing account yet.", error_code="billing_conflict"
    ),
}
"""How the billing refusals render: no message carries a secret, a header, a body or a Stripe id."""

_log = get_logger(__name__)


class LoggedAuditSink:
    """An ``AuditSink`` that writes each billing audit event as one structured log line.

    Flagvane has no org audit log yet, so billing changes are recorded in the API's logs, which
    hold no secrets: the shared service passes ids, plans and statuses only.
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
            actor: Who acted, ``stripe`` for the webhook.
            action: What happened, such as ``billing.customer.subscription.updated``.
            target: The Stripe object acted on.
            detail: Extra plain-text facts about the event.
        """
        _log.info(
            "Recorded a billing audit event.",
            extra={"org_id": org_id, "actor": actor, "action": action, "target": target, "detail": dict(detail)},
        )


class LazyBillingService:
    """Builds the `BillingService` on first use and keeps it, retrying after a configuration failure."""

    def __init__(self, build: Callable[[], BillingService]) -> None:
        """Hold the builder.

        Args:
            build: Builds the service, raising `StripeNotConfigured` while Stripe is not set up.
        """
        self._build = build
        self._service: BillingService | None = None

    def get(self) -> BillingService:
        """Return the service, building it the first time.

        Returns:
            The billing service.

        Raises:
            StripeNotConfigured: When the Stripe parameters are missing, unreadable or invalid.
        """
        if self._service is None:
            self._service = self._build()
        return self._service


def build_billing_service(settings: Settings) -> BillingService:
    """Build the billing service over the directory table and the Stripe settings in SSM.

    Args:
        settings: The API's settings, naming the tables.

    Returns:
        The billing service.

    Raises:
        StripeNotConfigured: When a Stripe parameter is unset, missing, unreadable or invalid.
    """
    try:
        stripe_settings = load_billing_stripe_settings()
    except (BotoCoreError, ClientError) as exc:
        msg = "the Stripe parameters could not be read"
        raise StripeNotConfigured(msg) from exc
    directory = Repository(settings.directory_table)
    return BillingService(
        StripeGateway(stripe_settings),
        DynamoOrgDirectory(directory, Repository(settings.flags_table)),
        CATALOGUE,
        events=DynamoWebhookEventStore(directory),
        audit=LoggedAuditSink(),
    )


def default_billing(settings: Settings) -> LazyBillingService:
    """The lazily built billing service the deployed API uses.

    Args:
        settings: The API's settings.

    Returns:
        A `LazyBillingService` over `build_billing_service`.
    """
    return LazyBillingService(lambda: build_billing_service(settings))


def billing_service(request: Request) -> LazyBillingService:
    """Return the application's billing service.

    Args:
        request: The incoming request.

    Returns:
        The `LazyBillingService` held on ``app.state``.
    """
    service: LazyBillingService = getattr(request.app.state, BILLING_STATE)
    return service


def billing_urls(settings: Settings, org_id: OrgId) -> BillingUrls:
    """Build where Stripe sends a customer back to, on the org's console billing page.

    Args:
        settings: The API's settings, naming the console's URL.
        org_id: The org.

    Returns:
        The Checkout success and cancel URLs and the portal return URL.

    Raises:
        StripeNotConfigured: When the console URL is unset or not https, rendered as 503.
    """
    console_url = (settings.identity_frontend_base_url or "").rstrip("/")
    page = console_url + CONSOLE_BILLING_PATH.replace("{org_id}", org_id)
    try:
        return BillingUrls(
            success_url=f"{page}?{CHECKOUT_PARAM}=success",
            cancel_url=f"{page}?{CHECKOUT_PARAM}=cancelled",
            return_url=page,
        )
    except ValidationError as exc:
        msg = "the console URL billing returns to is unset or not https"
        raise StripeNotConfigured(msg) from exc


class PlanCheckout(BaseModel):
    """The body of ``POST /v1/orgs/{org_id}/billing/checkout-session``.

    Attributes:
        lookup_key: The paid plan's price lookup key, such as ``flag_pro_monthly``.
    """

    model_config = ConfigDict(extra="forbid", strict=True)

    lookup_key: Annotated[str, Field(min_length=1, max_length=200)]


BillingReader = Annotated[OrgContext, Depends(require_org_permission("billing:read"))]
BillingManager = Annotated[OrgContext, Depends(require_org_permission("billing:manage"))]
Billing = Annotated[LazyBillingService, Depends(billing_service)]
ApiSettings = Annotated[Settings, Depends(get_settings)]

org_billing_router = APIRouter(prefix=ORG_BILLING_PREFIX, tags=["billing"])
"""The org billing routes; mounted behind the org context dependency, like the management routes."""


@org_billing_router.get("", responses={status.HTTP_403_FORBIDDEN: {"description": "The role lacks billing:read."}})
async def get_org_billing(
    ctx: BillingReader,
    directory: Annotated[OrgDirectory, Depends(org_directory)],
) -> BillingSummary:
    """Answer the org's plan, status and period from its stored billing state.

    An org that never subscribed is on the free plan. Nothing is read from Stripe.

    Args:
        ctx: The org context; the caller holds ``billing:read``.
        directory: The org directory holding the billing state.

    Returns:
        The org's billing summary.
    """
    stored = await directory.get_billing(ctx.org_id)
    state = BillingState(org_id=ctx.org_id) if stored is None else BillingState.from_item(stored)
    return billing_summary(state, CATALOGUE, now=datetime.now(UTC))


@org_billing_router.post(
    "/checkout-session",
    responses={
        status.HTTP_403_FORBIDDEN: {"description": "The role lacks billing:manage."},
        status.HTTP_409_CONFLICT: {"description": "The org already has a subscription."},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"description": "The plan is unknown or free."},
        status.HTTP_503_SERVICE_UNAVAILABLE: {"description": "Billing is not configured."},
    },
)
async def create_checkout_session(
    body: PlanCheckout,
    ctx: BillingManager,
    billing: Billing,
    settings: ApiSettings,
) -> SessionUrl:
    """Start a Stripe Checkout for a paid plan and answer its URL.

    The org's Stripe customer is created here, once, at its first Checkout. The plan takes
    effect when Stripe's ``checkout.session.completed`` webhook arrives, not here.

    Args:
        body: The plan to buy.
        ctx: The org context; the caller holds ``billing:manage``.
        billing: The billing service.
        settings: The API's settings, naming the console Checkout returns to.

    Returns:
        The Checkout Session URL.

    Raises:
        StripeNotConfigured: When Stripe or the console URL is not configured, rendered as 503.
        PriceUnavailable: When Stripe has no active price for the plan, rendered as 503.
        UnknownPlan: When the lookup key names no plan, rendered as 422.
        FreePlanCheckout: When the plan is free, rendered as 422.
        AlreadySubscribed: When the org already has a live subscription, rendered as 409.
    """
    urls = billing_urls(settings, ctx.org_id)
    service = await asyncio.to_thread(billing.get)
    url = await service.checkout_session(
        ctx,
        lookup_key=body.lookup_key,
        quantity=PRO_QUANTITY,
        success_url=urls.success_url,
        cancel_url=urls.cancel_url,
    )
    return SessionUrl(url=url)


@org_billing_router.post(
    "/portal-session",
    responses={
        status.HTTP_403_FORBIDDEN: {"description": "The role lacks billing:manage."},
        status.HTTP_409_CONFLICT: {"description": "The org has never been through Checkout."},
        status.HTTP_503_SERVICE_UNAVAILABLE: {"description": "Billing is not configured."},
    },
)
async def create_portal_session(ctx: BillingManager, billing: Billing, settings: ApiSettings) -> SessionUrl:
    """Open the Stripe customer portal for the org and answer its URL.

    Args:
        ctx: The org context; the caller holds ``billing:manage``.
        billing: The billing service.
        settings: The API's settings, naming the console the portal returns to.

    Returns:
        The portal session URL.

    Raises:
        StripeNotConfigured: When Stripe or the console URL is not configured, rendered as 503.
        NoStripeCustomer: When the org has no Stripe customer yet, rendered as 409.
    """
    urls = billing_urls(settings, ctx.org_id)
    service = await asyncio.to_thread(billing.get)
    url = await service.portal_session(ctx, return_url=urls.return_url)
    return SessionUrl(url=url)


billing_router = APIRouter(tags=["billing"])
"""The Stripe webhook route."""


@billing_router.post(
    WEBHOOK_PATH,
    responses={
        400: {"description": "The signature is missing or did not verify."},
        503: {"description": "Billing is not configured."},
    },
)
async def stripe_webhook(
    request: Request,
    billing: Annotated[LazyBillingService, Depends(billing_service)],
    stripe_signature: Annotated[str | None, Header(alias="Stripe-Signature")] = None,
) -> WebhookOutcome:
    """Verify, claim and apply one Stripe delivery.

    A delivery with no signature is refused before billing is configured, so the refusal is the
    same on every stage. A duplicate, stale or ignored event is still a 200, so Stripe stops
    retrying it.

    Args:
        request: The incoming request, whose raw body is what Stripe signed.
        billing: The billing service.
        stripe_signature: The ``Stripe-Signature`` header.

    Returns:
        What the service did with the delivery.

    Raises:
        StripeSignatureError: When the signature is missing, wrong or stale, rendered as 400.
        StripeNotConfigured: When the Stripe parameters are not set up, rendered as 503.
    """
    if not stripe_signature:
        msg = "the webhook delivery carries no Stripe-Signature header"
        raise StripeSignatureError(msg)
    payload = await request.body()
    service = await asyncio.to_thread(billing.get)
    return await service.handle_webhook(payload, stripe_signature)
