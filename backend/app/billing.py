"""Stripe billing for Flagvane orgs: the plan catalogue and the shared billing routes.

The routes are the shared ``webbpulse.billing.fastapi.billing_router``, built with
``org_prefix="/v1"``. ``GET /v1/orgs/{org_id}/billing`` answers the org's plan as the shared
``BillingSummary``, read from the directory table, with this UTC month's flag evaluations from the
counters in the flags table (``app.usage``), so it works before Stripe is configured.
``POST /v1/orgs/{org_id}/billing/checkout-session`` and ``POST
/v1/orgs/{org_id}/billing/portal-session`` answer a Stripe-hosted page to send the browser to. All
three sit under ``/v1/orgs``, behind the HTTP API's JWT authorizer, and declare ``billing:read`` or
``billing:manage``. Checkout and the portal answer 503 ``billing_unavailable`` until both the Stripe
parameters and an https console URL are configured.

``POST /billing/stripe/webhook`` stays outside ``/v1``, where the stripe-billing module registers
it. It verifies the ``Stripe-Signature`` header against the endpoint's signing secret, claims the
event id in the directory table so a redelivery is applied once, re-fetches the subscription from
Stripe and writes the org's billing state. The route is public on the HTTP API, since Stripe sends
no identity token; the signature is its only credential.

The Stripe API key and the signing secret are read from the SSM SecureString parameters named by
``STRIPE_API_KEY_PARAMETER`` and ``STRIPE_WEBHOOK_SECRET_PARAMETER``, on the first Stripe call
rather than at import, so the API starts before billing is configured and answers 503 until it is.

``cancel_org_subscriptions`` ends an org's billing for ``DELETE /v1/orgs/{org_id}``, which calls it before
deleting anything.
"""

import asyncio
import threading
from collections.abc import Callable, Mapping, Sequence
from typing import Any, Final, override

from botocore.exceptions import BotoCoreError, ClientError
from fastapi import APIRouter
from pydantic import ValidationError
from webbpulse.billing.core import Entitlements, Limit, Plan, PlanCatalogue
from webbpulse.billing.fastapi import BillingUrls, billing_router
from webbpulse.billing.stripe import BillingDirectory, BillingService, load_billing_stripe_settings
from webbpulse.billing.usage import UsageReader
from webbpulse.integrations.stripe import (
    BillingGateway,
    CheckoutLineItem,
    PaymentMethodCollection,
    StripeEvent,
    StripeGateway,
    StripeNotConfigured,
    StripeSignatureError,
)
from webbpulse.logging import get_logger
from webbpulse.tenancy.core import Org, OrgId
from webbpulse.tenancy.store import DynamoWebhookEventStore

from app.config import Settings
from app.routes import caller_claims
from app.tables import physical_repository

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

FREE_SEATS: Final = 3
"""Members an org without a working Pro plan may have, matching ``stripe_pricing.free_seats``."""

PRO_INCLUDED_EVALUATIONS: Final = 10_000_000
"""Evaluations Pro includes a month, matching ``stripe_pricing.pro_included_evaluations``."""

PRO_MAX_QUANTITY: Final = 1
"""Pro is priced per org, so one Checkout buys exactly one."""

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
            max_quantity=PRO_MAX_QUANTITY,
        ),
    ),
    free_plan=FREE_LOOKUP_KEY,
)
"""Flagvane's plans, keyed by the lookup keys ``terraform/stripe.tf`` gives the Stripe prices."""

WEBHOOK_PATH: Final = "/billing/stripe/webhook"
"""The shared route the stripe-billing module registers the webhook endpoint at."""

ORG_PREFIX: Final = "/v1"
"""The prefix the org billing routes take, putting them inside the JWT-authorized ``/v1/orgs`` tree."""

CONSOLE_BILLING_PATH: Final = "/orgs/{org_id}/billing"
"""The console page Checkout and the portal send the customer back to; the shared router fills in ``{org_id}``."""

CHECKOUT_PARAM: Final = "checkout"
"""The query parameter telling the console's billing page how Checkout ended."""

UNCONFIGURED_CONSOLE_URL: Final = "https://console.invalid"
"""The console URL the routes are built with while none is configured; `ConsoleGatedGateway` keeps it from Stripe."""

SUBSCRIPTION_CANCELLED_ACTION: Final = "billing.subscription_cancelled"
"""The audit action recorded for each subscription an org's deletion cancels."""

_MISSING_RESOURCE: Final = "resource_missing"

_log = get_logger(__name__)


class SubscriptionCancellationError(Exception):
    """An org's subscriptions could not be confirmed cancelled, so the org must not be deleted.

    Attributes:
        org_id: The org.
    """

    def __init__(self, org_id: OrgId) -> None:
        """Name the org.

        Args:
            org_id: The org.
        """
        super().__init__(f"the subscriptions of org {org_id} could not be confirmed cancelled")
        self.org_id = org_id


def seat_limit(granted: Entitlements) -> int | None:
    """Read how many members an org's plan allows.

    Args:
        granted: The org's entitlements.

    Returns:
        ``None``, no limit, while Pro is in force, and `FREE_SEATS` otherwise.
    """
    if granted.can_work and granted.plan is not None and granted.plan.lookup_key == PRO_LOOKUP_KEY:
        return None
    return FREE_SEATS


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


class LazyStripeGateway(BillingGateway):
    """A `BillingGateway` that builds the real gateway on its first Stripe call and keeps it.

    A failed build is retried on the next call, so the API recovers once the Stripe parameters
    exist without a restart. A webhook delivery with no signature is refused before anything is
    built, so that refusal is the same on every stage.
    """

    def __init__(self, build: Callable[[], BillingGateway]) -> None:
        """Hold the builder.

        Args:
            build: Builds the gateway, raising `StripeNotConfigured` while Stripe is not set up.
        """
        self._build = build
        self._gateway: BillingGateway | None = None
        self._lock = threading.Lock()

    def __repr__(self) -> str:
        """Name the class only, since the built gateway's settings carry the keys.

        Returns:
            ``LazyStripeGateway()``.
        """
        return "LazyStripeGateway()"

    def _get(self) -> BillingGateway:
        """Return the gateway, building it the first time.

        Returns:
            The built gateway.

        Raises:
            StripeNotConfigured: When the Stripe parameters are missing, unreadable or invalid.
        """
        with self._lock:
            if self._gateway is None:
                self._gateway = self._build()
            return self._gateway

    @override
    def find_price_id(self, lookup_key: str) -> str | None:
        """Return the id of the active price carrying ``lookup_key``.

        Args:
            lookup_key: The price's lookup key.

        Returns:
            The price id, or None when Stripe has no active price for it.
        """
        return self._get().find_price_id(lookup_key)

    @override
    def find_customer_ids(self, owner_key: str, owner_id: str) -> list[str]:
        """Return the owner's customer ids by metadata, oldest first.

        Args:
            owner_key: The metadata key naming the owner.
            owner_id: The owner's id.

        Returns:
            The customer ids.
        """
        return self._get().find_customer_ids(owner_key, owner_id)

    @override
    def ensure_customer(
        self,
        *,
        owner_key: str,
        owner_id: str,
        email: str | None = None,
        name: str | None = None,
        metadata: Mapping[str, str] | None = None,
        customer_id: str | None = None,
    ) -> str:
        """Return the owner's one customer id, creating it at most once.

        Args:
            owner_key: The metadata key naming the owner.
            owner_id: The owner's id.
            email: The customer's email.
            name: The customer's name.
            metadata: Extra metadata for a new customer.
            customer_id: A customer id already known for the owner.

        Returns:
            The customer id.
        """
        return self._get().ensure_customer(
            owner_key=owner_key,
            owner_id=owner_id,
            email=email,
            name=name,
            metadata=metadata,
            customer_id=customer_id,
        )

    @override
    def create_checkout_session(
        self,
        *,
        customer_id: str,
        price_id: str | None = None,
        reference_id: str,
        success_url: str,
        cancel_url: str,
        quantity: int = 1,
        metadata: Mapping[str, str] | None = None,
        line_items: Sequence[CheckoutLineItem] | None = None,
        trial_period_days: int | None = None,
        payment_method_collection: PaymentMethodCollection | None = None,
    ) -> str:
        """Create a subscription Checkout Session and return its URL.

        Args:
            customer_id: The customer buying.
            price_id: The single price bought, when ``line_items`` is not given.
            reference_id: The session's client reference id.
            success_url: Where Stripe sends the customer after paying.
            cancel_url: Where Stripe sends the customer on cancel.
            quantity: The quantity of ``price_id``.
            metadata: Metadata for the session and subscription.
            line_items: The prices bought, instead of ``price_id``.
            trial_period_days: The trial length, if any.
            payment_method_collection: When Checkout collects a payment method.

        Returns:
            The Checkout Session URL.
        """
        return self._get().create_checkout_session(
            customer_id=customer_id,
            price_id=price_id,
            reference_id=reference_id,
            success_url=success_url,
            cancel_url=cancel_url,
            quantity=quantity,
            metadata=metadata,
            line_items=line_items,
            trial_period_days=trial_period_days,
            payment_method_collection=payment_method_collection,
        )

    @override
    def create_portal_session(self, *, customer_id: str, return_url: str) -> str:
        """Create a billing portal session and return its URL.

        Args:
            customer_id: The customer the portal manages.
            return_url: Where the portal sends the customer back to.

        Returns:
            The portal session URL.
        """
        return self._get().create_portal_session(customer_id=customer_id, return_url=return_url)

    @override
    def retrieve_subscription(self, subscription_id: str) -> dict[str, Any]:
        """Return the subscription as a plain dict.

        Args:
            subscription_id: The subscription.

        Returns:
            The subscription.
        """
        return self._get().retrieve_subscription(subscription_id)

    @override
    def set_quantity(self, subscription_id: str, item_id: str, quantity: int) -> dict[str, Any]:
        """Set a subscription item's quantity and return the subscription.

        Args:
            subscription_id: The subscription.
            item_id: The subscription item.
            quantity: The new quantity.

        Returns:
            The subscription.
        """
        return self._get().set_quantity(subscription_id, item_id, quantity)

    @override
    def cancel_subscriptions(self, customer_id: str) -> list[str]:
        """Cancel every live subscription of a customer.

        Args:
            customer_id: The customer.

        Returns:
            The ids cancelled.
        """
        return self._get().cancel_subscriptions(customer_id)

    @override
    def cancel_owner_subscriptions(self, owner_key: str, owner_id: str) -> list[str]:
        """Cancel every live subscription of every customer the owner holds.

        Args:
            owner_key: The metadata key naming the owner.
            owner_id: The owner's id.

        Returns:
            The ids cancelled.
        """
        return self._get().cancel_owner_subscriptions(owner_key, owner_id)

    @override
    def verify_webhook(self, payload: bytes, signature_header: str | None) -> StripeEvent:
        """Verify a delivery against the signing secret and parse its event.

        Args:
            payload: The raw request body.
            signature_header: The ``Stripe-Signature`` header.

        Returns:
            The verified event.

        Raises:
            StripeSignatureError: When the delivery carries no signature, checked before Stripe
                is configured, or the signature does not verify.
        """
        if not signature_header:
            msg = "the webhook delivery carries no Stripe-Signature header"
            raise StripeSignatureError(msg)
        return self._get().verify_webhook(payload, signature_header)


class ConsoleGatedGateway(LazyStripeGateway):
    """A gateway refusing the customer-facing calls while no https console URL is configured.

    Stripe can only send a customer back to an https page, so without one Checkout and the portal
    answer 503 before any Stripe customer or session is created. The webhook's calls pass through,
    since it never sends anyone to the console.
    """

    def __init__(self, inner: BillingGateway) -> None:
        """Wrap a gateway.

        Args:
            inner: The gateway the webhook's calls go to.
        """
        super().__init__(lambda: inner)

    def __repr__(self) -> str:
        """Name the class only.

        Returns:
            ``ConsoleGatedGateway()``.
        """
        return "ConsoleGatedGateway()"

    @override
    def find_price_id(self, lookup_key: str) -> str | None:
        """Refuse, since Checkout cannot return to the console.

        Args:
            lookup_key: The price's lookup key.

        Raises:
            StripeNotConfigured: Always.
        """
        del lookup_key
        raise _console_unset()

    @override
    def ensure_customer(
        self,
        *,
        owner_key: str,
        owner_id: str,
        email: str | None = None,
        name: str | None = None,
        metadata: Mapping[str, str] | None = None,
        customer_id: str | None = None,
    ) -> str:
        """Refuse, so no Stripe customer is created for a Checkout that cannot finish.

        Args:
            owner_key: The metadata key naming the owner.
            owner_id: The owner's id.
            email: The customer's email.
            name: The customer's name.
            metadata: Extra metadata for a new customer.
            customer_id: A customer id already known for the owner.

        Raises:
            StripeNotConfigured: Always.
        """
        del owner_key, owner_id, email, name, metadata, customer_id
        raise _console_unset()

    @override
    def create_checkout_session(
        self,
        *,
        customer_id: str,
        price_id: str | None = None,
        reference_id: str,
        success_url: str,
        cancel_url: str,
        quantity: int = 1,
        metadata: Mapping[str, str] | None = None,
        line_items: Sequence[CheckoutLineItem] | None = None,
        trial_period_days: int | None = None,
        payment_method_collection: PaymentMethodCollection | None = None,
    ) -> str:
        """Refuse, since Checkout cannot return to the console.

        Args:
            customer_id: The customer buying.
            price_id: The single price bought.
            reference_id: The session's client reference id.
            success_url: Where Stripe would send the customer after paying.
            cancel_url: Where Stripe would send the customer on cancel.
            quantity: The quantity of ``price_id``.
            metadata: Metadata for the session and subscription.
            line_items: The prices bought.
            trial_period_days: The trial length, if any.
            payment_method_collection: When Checkout collects a payment method.

        Raises:
            StripeNotConfigured: Always.
        """
        del customer_id, price_id, reference_id, success_url, cancel_url, quantity
        del metadata, line_items, trial_period_days, payment_method_collection
        raise _console_unset()

    @override
    def create_portal_session(self, *, customer_id: str, return_url: str) -> str:
        """Refuse, since the portal cannot return to the console.

        Args:
            customer_id: The customer the portal manages.
            return_url: Where the portal would send the customer back to.

        Raises:
            StripeNotConfigured: Always.
        """
        del customer_id, return_url
        raise _console_unset()


def _console_unset() -> StripeNotConfigured:
    """Build the refusal for a customer-facing call while the console URL is unset or not https.

    Returns:
        The error, rendered as 503 ``billing_unavailable``.
    """
    return StripeNotConfigured("the console URL billing returns to is unset or not https")


def build_stripe_gateway() -> StripeGateway:
    """Build the Stripe gateway from the Stripe settings in SSM.

    Returns:
        The gateway.

    Raises:
        StripeNotConfigured: When a Stripe parameter is unset, missing, unreadable or invalid.
    """
    try:
        stripe_settings = load_billing_stripe_settings()
    except (BotoCoreError, ClientError) as exc:
        msg = "the Stripe parameters could not be read"
        raise StripeNotConfigured(msg) from exc
    return StripeGateway(stripe_settings)


def _cancel_customer(gateway: BillingGateway, customer_id: str) -> list[str]:
    """Cancel a customer's live subscriptions at once, treating a customer Stripe does not hold as done.

    Args:
        gateway: The Stripe gateway.
        customer_id: The customer.

    Returns:
        The ids cancelled, empty when every subscription had already ended.

    Raises:
        stripe.StripeError: When Stripe failed for any other reason.
    """
    import stripe  # noqa: PLC0415

    try:
        return gateway.cancel_subscriptions(customer_id)
    except stripe.InvalidRequestError as exc:
        if exc.code == _MISSING_RESOURCE and exc.param == "customer":
            return []
        raise


def _subscription_customer(gateway: BillingGateway, subscription_id: str) -> str | None:
    """Look up the customer a subscription bills, for an org that stored only the subscription.

    Args:
        gateway: The Stripe gateway.
        subscription_id: The subscription.

    Returns:
        The customer id, or None when Stripe does not hold the subscription.

    Raises:
        stripe.StripeError: When Stripe failed for any other reason.
    """
    import stripe  # noqa: PLC0415

    try:
        return str(gateway.retrieve_subscription(subscription_id)["customer"])
    except stripe.InvalidRequestError as exc:
        if exc.code == _MISSING_RESOURCE:
            return None
        raise


async def cancel_org_subscriptions(service: BillingService, org: Org, *, actor: str) -> None:
    """Cancel every live subscription of an org immediately, without proration or a final invoice.

    It covers the customer linked to the org and the one in its billing state, or the customer of
    the stored subscription when neither is stored. An org with no stored id makes no Stripe call,
    so a customer created by a Checkout whose webhook never arrived is not found. Repeating it is
    safe: an ended subscription or a missing customer has nothing to cancel. Each cancelled
    subscription is audited.

    Args:
        service: The billing service.
        org: The org being deleted.
        actor: Who asked for the deletion, for the audit events.

    Raises:
        SubscriptionCancellationError: When the org has a stored id and Stripe failed or is
            not configured.
    """
    state = await service.state(org.org_id)
    customers = {customer for customer in (org.stripe_customer_id, state.stripe_customer_id) if customer}
    subscription = state.stripe_subscription_id
    if not customers and not subscription:
        return
    import stripe  # noqa: PLC0415

    try:
        if not customers and subscription:
            found = await asyncio.to_thread(_subscription_customer, service.gateway, subscription)
            customers = {found} if found else set()
        for customer_id in sorted(customers):
            for subscription_id in await asyncio.to_thread(_cancel_customer, service.gateway, customer_id):
                await service.audit.emit(
                    org.org_id,
                    actor=actor,
                    action=SUBSCRIPTION_CANCELLED_ACTION,
                    target=subscription_id,
                    detail={"customer_id": customer_id, "reason": "org_deletion"},
                )
    except (StripeNotConfigured, stripe.StripeError) as exc:
        raise SubscriptionCancellationError(org.org_id) from exc


def build_billing_service(
    settings: Settings, directory: BillingDirectory, usage: UsageReader | None = None
) -> BillingService:
    """Build the billing service the deployed API uses, over a gateway built on first use.

    Args:
        settings: The API's settings, naming the directory table webhook events are claimed in.
        directory: The org directory holding billing state.
        usage: Reads the org's usage for the summary, such as a ``CounterUsageReader``; None
            leaves the summary without usage.

    Returns:
        The billing service. Nothing is read from SSM until its first Stripe call.
    """
    return BillingService(
        LazyStripeGateway(build_stripe_gateway),
        directory,
        CATALOGUE,
        events=DynamoWebhookEventStore(physical_repository(settings.directory_table)),
        audit=LoggedAuditSink(),
        usage=usage,
    )


def console_billing_urls(settings: Settings) -> BillingUrls | None:
    """Build where Stripe sends a customer back to, on the org's console billing page.

    Args:
        settings: The API's settings, naming the console's URL.

    Returns:
        The Checkout success and cancel URLs and the portal return URL, each holding ``{org_id}``,
        or None when the console URL is unset or not https.
    """
    page = (settings.identity_frontend_base_url or "").rstrip("/") + CONSOLE_BILLING_PATH
    try:
        return BillingUrls(
            success_url=f"{page}?{CHECKOUT_PARAM}=success",
            cancel_url=f"{page}?{CHECKOUT_PARAM}=cancelled",
            return_url=page,
        )
    except ValidationError:
        return None


def build_billing_router(service: BillingService, settings: Settings) -> APIRouter:
    """Build the shared billing routes for Flagvane: the org routes under ``/v1`` and the webhook.

    While no https console URL is configured the routes run over a copy of ``service`` whose
    gateway refuses Checkout and the portal, so they answer 503 while the summary and the webhook
    keep working.

    Args:
        service: The billing service.
        settings: The API's settings, naming the console Stripe sends customers back to.

    Returns:
        The router, tagged ``billing``.
    """
    urls = console_billing_urls(settings)
    if urls is None:
        urls = BillingUrls(
            success_url=UNCONFIGURED_CONSOLE_URL,
            cancel_url=UNCONFIGURED_CONSOLE_URL,
            return_url=UNCONFIGURED_CONSOLE_URL,
        )
        service = BillingService(
            ConsoleGatedGateway(service.gateway),
            service.directory,
            service.catalogue,
            events=service.events,
            audit=service.audit,
            notifier=service.notifier,
            usage=service.usage,
        )
    router = APIRouter(tags=["billing"])
    router.include_router(billing_router(service, urls=urls, claims_dependency=caller_claims, org_prefix=ORG_PREFIX))
    return router
