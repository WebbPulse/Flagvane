"""Stripe billing for Flagvane orgs: the plan catalogue and ``POST /billing/stripe/webhook``.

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
from typing import Annotated, Final

from botocore.exceptions import BotoCoreError, ClientError
from fastapi import APIRouter, Depends, Header, Request
from webbpulse.billing.core import Limit, Plan, PlanCatalogue
from webbpulse.billing.stripe import BillingService, WebhookOutcome, load_billing_stripe_settings
from webbpulse.dynamodb import Repository
from webbpulse.http import ErrorSpec, ExceptionMap
from webbpulse.integrations.stripe import StripeGateway, StripeNotConfigured, StripeSignatureError
from webbpulse.logging import get_logger
from webbpulse.tenancy.core import OrgId
from webbpulse.tenancy.store import DynamoOrgDirectory, DynamoWebhookEventStore

from app.config import Settings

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

BILLING_EXCEPTIONS: ExceptionMap = {
    StripeSignatureError: ErrorSpec(
        400, message="The webhook signature did not verify.", error_code="invalid_signature"
    ),
    StripeNotConfigured: ErrorSpec(503, message="Billing is not configured.", error_code="billing_unavailable"),
}
"""How the webhook's refusals render: neither message carries the secret, the header or the body."""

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
