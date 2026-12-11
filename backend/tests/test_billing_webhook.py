"""``POST /billing/stripe/webhook``: verified, exactly-once Stripe deliveries that keep an org's billing in step."""

import asyncio
import json
import time
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from http import HTTPStatus
from typing import Any

import boto3
import pytest
from fastapi.testclient import TestClient
from httpx2 import Response
from webbpulse.billing.core import BillingState
from webbpulse.billing.stripe import BillingService
from webbpulse.dynamodb import Repository
from webbpulse.integrations.stripe import BillingGateway, StripeNotConfigured
from webbpulse.tenancy.core import OrgId
from webbpulse.tenancy.store import DynamoWebhookEventStore
from webbpulse.testing import FakeStripeGateway, sign_stripe_payload

from app.billing import (
    CATALOGUE,
    PRO_EVALUATIONS_LOOKUP_KEY,
    PRO_LOOKUP_KEY,
    PRODUCT,
    WEBHOOK_PATH,
    LazyStripeGateway,
    build_billing_service,
    build_stripe_gateway,
)
from app.config import get_settings
from app.main import create_app
from tests.conftest import DIRECTORY_TABLE, Tenancy

SECRET = "whsec_test_signing_secret"  # noqa: S105
FORGED_SECRET = "whsec_not_the_endpoint_secret"  # noqa: S105
CUSTOMER = "cus_test_1"
STRIPE_SIGNATURE = "Stripe-Signature"


@dataclass
class RecordingAudit:
    """An ``AuditSink`` that keeps every action it is given.

    Attributes:
        actions: The audit actions emitted, in order.
    """

    actions: list[str] = field(default_factory=list)

    async def emit(
        self,
        org_id: OrgId,
        *,
        actor: str,
        action: str,
        target: str,
        detail: Mapping[str, str],
    ) -> None:
        """Record the action.

        Args:
            org_id: The org.
            actor: Who acted.
            action: What happened.
            target: The object acted on.
            detail: Extra facts.
        """
        del org_id, actor, target, detail
        self.actions.append(action)


@dataclass(frozen=True)
class Billing:
    """The webhook under test and the seams behind it.

    Attributes:
        client: A client for the application.
        service: The billing service the webhook runs.
        gateway: The fake Stripe the service re-fetches subscriptions from.
        audit: The audit events the service emitted.
        org_id: An org with no billing yet.
    """

    client: TestClient
    service: BillingService
    gateway: FakeStripeGateway
    audit: RecordingAudit
    org_id: OrgId

    def state(self) -> BillingState:
        """Return the org's stored billing state.

        Returns:
            The billing state.
        """
        return asyncio.run(self.service.state(self.org_id))

    def subscribe(self, *, status: str = "active", metered: bool = True) -> str:
        """Seed a Pro subscription for the org's customer in the fake Stripe.

        Args:
            status: The subscription's status.
            metered: Whether to add the metered evaluations item.

        Returns:
            The subscription id.
        """
        subscription = self.gateway.add_subscription(
            CUSTOMER,
            status=status,
            lookup_key=PRO_LOOKUP_KEY,
            metadata={"product": PRODUCT, "org_id": self.org_id},
            current_period_end=int(time.time()) + 30 * 86400,
        )
        if metered:
            items: list[dict[str, Any]] = self.gateway.subscriptions[subscription["id"]]["items"]["data"]
            items.append({"id": "si_metered", "price": {"id": "price_eval", "lookup_key": PRO_EVALUATIONS_LOOKUP_KEY}})
        return str(subscription["id"])

    def deliver(self, event: Mapping[str, object], *, secret: str = SECRET, timestamp: int | None = None) -> Response:
        """Sign and post one event, as Stripe does.

        Args:
            event: The event body.
            secret: The secret to sign with.
            timestamp: When the delivery was signed, defaulting to now.

        Returns:
            The response.
        """
        payload = json.dumps(event).encode()
        signature = sign_stripe_payload(payload, secret, timestamp=timestamp)
        return self.client.post(
            WEBHOOK_PATH, content=payload, headers={STRIPE_SIGNATURE: signature, "Content-Type": "application/json"}
        )


def _event(
    event_id: str, event_type: str, data_object: Mapping[str, object], *, created: int | None = None
) -> dict[str, object]:
    """Build a Stripe event body.

    Args:
        event_id: The event id.
        event_type: The event type.
        data_object: The event's ``data.object``.
        created: When the event was created, defaulting to now.

    Returns:
        The event.
    """
    return {
        "id": event_id,
        "object": "event",
        "type": event_type,
        "created": created if created is not None else int(time.time()),
        "livemode": False,
        "data": {"object": dict(data_object)},
    }


def _subscription_object(subscription_id: str, org_id: OrgId) -> dict[str, object]:
    """Build the ``data.object`` of a subscription event.

    Args:
        subscription_id: The subscription.
        org_id: The org it was bought for.

    Returns:
        The subscription object.
    """
    return {
        "id": subscription_id,
        "object": "subscription",
        "customer": CUSTOMER,
        "metadata": {"product": PRODUCT, "org_id": org_id},
    }


def _checkout_object(subscription_id: str, org_id: OrgId, *, product: str = PRODUCT) -> dict[str, object]:
    """Build the ``data.object`` of a completed subscription Checkout.

    Args:
        subscription_id: The subscription Checkout started.
        org_id: The org Checkout was started for.
        product: The product the session is tagged with.

    Returns:
        The Checkout Session object.
    """
    return {
        "id": "cs_test_1",
        "object": "checkout.session",
        "mode": "subscription",
        "client_reference_id": org_id,
        "customer": CUSTOMER,
        "subscription": subscription_id,
        "metadata": {"product": product, "org_id": org_id},
    }


@pytest.fixture
def billing(tenancy: Tenancy) -> Iterator[Billing]:
    """The application with its webhook over a fake Stripe and the moto directory table.

    Args:
        tenancy: The test tables and stores.

    Yields:
        The webhook under test.
    """
    gateway = FakeStripeGateway(prices={PRO_LOOKUP_KEY: "price_pro"}, webhook_secret=SECRET)
    audit = RecordingAudit()
    service = BillingService(
        gateway,
        tenancy.directory,
        CATALOGUE,
        events=DynamoWebhookEventStore(Repository(DIRECTORY_TABLE)),
        audit=audit,
    )
    application = create_app(
        store=tenancy.store,
        directory=tenancy.directory,
        sdk_keys=tenancy.sdk_keys,
        billing=service,
    )
    with TestClient(application) as client:
        yield Billing(client, service, gateway, audit, tenancy.create_org("acme"))


def test_a_forged_signature_is_refused_and_changes_nothing(billing: Billing) -> None:
    """A delivery signed with another secret is a 400, and no billing is written."""
    subscription_id = billing.subscribe()

    response = billing.deliver(
        _event("evt_forged", "checkout.session.completed", _checkout_object(subscription_id, billing.org_id)),
        secret=FORGED_SECRET,
    )

    assert response.status_code == HTTPStatus.BAD_REQUEST
    assert response.json()["error_code"] == "invalid_signature"
    assert SECRET not in response.text
    assert billing.state().stripe_subscription_id is None
    assert billing.audit.actions == []


def test_a_delivery_without_a_signature_is_refused(billing: Billing) -> None:
    """No ``Stripe-Signature`` header is a 400."""
    response = billing.client.post(WEBHOOK_PATH, json=_event("evt_unsigned", "invoice.payment_failed", {}))

    assert response.status_code == HTTPStatus.BAD_REQUEST
    assert response.json()["error_code"] == "invalid_signature"


def test_a_stale_signature_is_refused(billing: Billing) -> None:
    """A delivery signed more than five minutes ago is a 400, so a captured one cannot be replayed."""
    subscription_id = billing.subscribe()

    response = billing.deliver(
        _event("evt_old", "customer.subscription.updated", _subscription_object(subscription_id, billing.org_id)),
        timestamp=int(time.time()) - 3600,
    )

    assert response.status_code == HTTPStatus.BAD_REQUEST


def test_a_tampered_body_is_refused(billing: Billing) -> None:
    """A body changed after signing no longer verifies."""
    payload = json.dumps(_event("evt_tampered", "invoice.payment_failed", {"id": "in_1"})).encode()
    signature = sign_stripe_payload(payload, SECRET)

    response = billing.client.post(WEBHOOK_PATH, content=payload + b" ", headers={STRIPE_SIGNATURE: signature})

    assert response.status_code == HTTPStatus.BAD_REQUEST


def test_a_completed_checkout_links_the_customer_and_activates_the_org(billing: Billing, tenancy: Tenancy) -> None:
    """``checkout.session.completed`` puts the org on Pro, links its customer and lists it as metered."""
    subscription_id = billing.subscribe()

    response = billing.deliver(
        _event("evt_checkout", "checkout.session.completed", _checkout_object(subscription_id, billing.org_id))
    )

    assert response.status_code == HTTPStatus.OK
    assert response.json()["result"] == "processed"
    assert response.json()["org_id"] == billing.org_id
    state = billing.state()
    assert state.plan_lookup_key == PRO_LOOKUP_KEY
    assert state.status == "active"
    assert state.stripe_customer_id == CUSTOMER
    assert state.metered is True
    org = asyncio.run(tenancy.directory.org_by_external("stripe_customer", CUSTOMER))
    assert org is not None
    assert org.org_id == billing.org_id
    assert org.status == "active"
    assert asyncio.run(tenancy.directory.metered_org_ids()) == (billing.org_id,)


def test_a_checkout_for_another_product_is_ignored(billing: Billing) -> None:
    """A Checkout tagged for another product is acknowledged and not applied."""
    subscription_id = billing.subscribe()

    response = billing.deliver(
        _event(
            "evt_other", "checkout.session.completed", _checkout_object(subscription_id, billing.org_id, product="tf")
        )
    )

    assert response.status_code == HTTPStatus.OK
    assert response.json()["result"] == "ignored"
    assert billing.state().stripe_subscription_id is None


@pytest.mark.parametrize("event_type", ["customer.subscription.created", "customer.subscription.updated"])
def test_a_subscription_event_syncs_the_subscription(billing: Billing, event_type: str) -> None:
    """A created or updated subscription is re-fetched and written onto the org it names."""
    subscription_id = billing.subscribe(status="trialing")

    response = billing.deliver(
        _event(f"evt_{event_type}", event_type, _subscription_object(subscription_id, billing.org_id))
    )

    assert response.status_code == HTTPStatus.OK
    assert response.json()["result"] == "processed"
    state = billing.state()
    assert state.stripe_subscription_id == subscription_id
    assert state.status == "trialing"
    assert state.plan_lookup_key == PRO_LOOKUP_KEY
    assert billing.audit.actions[-1] == f"billing.{event_type}"


def test_a_deleted_subscription_ends_billing_and_unlists_the_org(billing: Billing, tenancy: Tenancy) -> None:
    """``customer.subscription.deleted`` records the end and stops usage reporting for the org."""
    subscription_id = billing.subscribe()
    billing.deliver(
        _event("evt_start", "checkout.session.completed", _checkout_object(subscription_id, billing.org_id))
    )
    billing.gateway.subscriptions[subscription_id]["status"] = "canceled"

    response = billing.deliver(
        _event(
            "evt_deleted",
            "customer.subscription.deleted",
            _subscription_object(subscription_id, billing.org_id),
            created=int(time.time()) + 1,
        )
    )

    assert response.status_code == HTTPStatus.OK
    assert response.json()["result"] == "processed"
    state = billing.state()
    assert state.status == "canceled"
    assert state.ended_at is not None
    assert asyncio.run(tenancy.directory.metered_org_ids()) == ()


def test_a_failed_payment_marks_the_org_past_due(billing: Billing) -> None:
    """``invoice.payment_failed`` starts the grace period on the org's subscription."""
    subscription_id = billing.subscribe()
    billing.deliver(
        _event("evt_start", "checkout.session.completed", _checkout_object(subscription_id, billing.org_id))
    )
    billing.gateway.subscriptions[subscription_id]["status"] = "past_due"
    invoice = {"id": "in_failed", "object": "invoice", "customer": CUSTOMER, "subscription": subscription_id}

    response = billing.deliver(_event("evt_failed", "invoice.payment_failed", invoice, created=int(time.time()) + 1))

    assert response.status_code == HTTPStatus.OK
    assert response.json()["result"] == "processed"
    state = billing.state()
    assert state.status == "past_due"
    assert state.past_due_since is not None
    assert billing.audit.actions[-1] == "billing.invoice.payment_failed"


def test_a_redelivered_event_is_applied_once(billing: Billing) -> None:
    """The same event id delivered twice is acknowledged both times and applied once."""
    subscription_id = billing.subscribe()
    event = _event("evt_twice", "checkout.session.completed", _checkout_object(subscription_id, billing.org_id))

    first = billing.deliver(event)
    second = billing.deliver(event)

    assert first.status_code == HTTPStatus.OK
    assert first.json()["result"] == "processed"
    assert second.status_code == HTTPStatus.OK
    assert second.json()["result"] == "duplicate"
    assert billing.audit.actions.count("billing.checkout_completed") == 1


def test_an_unhandled_event_type_is_acknowledged(billing: Billing) -> None:
    """An event the webhook does not act on is a 200, so Stripe stops retrying it."""
    response = billing.deliver(_event("evt_customer", "customer.created", {"id": CUSTOMER, "object": "customer"}))

    assert response.status_code == HTTPStatus.OK
    assert response.json()["result"] == "ignored"


def test_unconfigured_billing_answers_503_but_still_refuses_unsigned_deliveries(tenancy: Tenancy) -> None:
    """Before the Stripe parameters exist a signed delivery is a 503, and an unsigned one is still a 400."""

    def unconfigured() -> BillingGateway:
        """Fail as the builder does before the parameters exist.

        Raises:
            StripeNotConfigured: Always.
        """
        msg = "the Stripe configuration is missing STRIPE_API_KEY"
        raise StripeNotConfigured(msg)

    application = create_app(
        store=tenancy.store,
        directory=tenancy.directory,
        sdk_keys=tenancy.sdk_keys,
        billing=_service(tenancy, LazyStripeGateway(unconfigured)),
    )
    payload = json.dumps(_event("evt_early", "invoice.payment_failed", {"id": "in_1"})).encode()
    with TestClient(application) as client:
        signed = client.post(
            WEBHOOK_PATH, content=payload, headers={STRIPE_SIGNATURE: sign_stripe_payload(payload, SECRET)}
        )
        unsigned = client.post(WEBHOOK_PATH, content=payload)

    assert signed.status_code == HTTPStatus.SERVICE_UNAVAILABLE
    assert signed.json()["error_code"] == "billing_unavailable"
    assert unsigned.status_code == HTTPStatus.BAD_REQUEST


def test_the_deployed_builder_reads_the_secrets_from_ssm(tenancy: Tenancy, monkeypatch: pytest.MonkeyPatch) -> None:
    """The builder reads both SecureStrings on first use and the service verifies with the stored signing secret."""
    ssm = boto3.client("ssm", region_name="us-west-2")
    ssm.put_parameter(Name="/flag/test/stripe/api-key", Value="rk_test_key", Type="SecureString")
    ssm.put_parameter(Name="/flag/test/stripe/webhook-signing-secret", Value=SECRET, Type="SecureString")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-west-2")
    monkeypatch.setenv("STRIPE_API_KEY_PARAMETER", "/flag/test/stripe/api-key")
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET_PARAMETER", "/flag/test/stripe/webhook-signing-secret")
    payload = json.dumps(_event("evt_ssm", "customer.created", {"id": CUSTOMER, "object": "customer"})).encode()

    service = build_billing_service(get_settings(), tenancy.directory)
    outcome = asyncio.run(service.handle_webhook(payload, sign_stripe_payload(payload, SECRET)))

    assert outcome.result == "ignored"


def test_a_missing_ssm_parameter_is_not_configured(tenancy: Tenancy, monkeypatch: pytest.MonkeyPatch) -> None:
    """A parameter that does not exist yet surfaces as ``StripeNotConfigured``, which the route answers 503."""
    del tenancy
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-west-2")
    monkeypatch.setenv("STRIPE_API_KEY_PARAMETER", "/flag/test/stripe/api-key")
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET_PARAMETER", "/flag/test/stripe/webhook-signing-secret")

    with pytest.raises(StripeNotConfigured):
        build_stripe_gateway()


def test_the_webhook_route_is_published(billing: Billing) -> None:
    """The OpenAPI document lists the webhook as a POST."""
    paths = billing.client.get("/openapi.json").json()["paths"]

    assert "post" in paths[WEBHOOK_PATH]


def _service(tenancy: Tenancy, gateway: BillingGateway) -> BillingService:
    """Build the billing service over a Stripe gateway and the moto directory.

    Args:
        tenancy: The test tables and stores.
        gateway: The Stripe gateway.

    Returns:
        The billing service.
    """
    return BillingService(
        gateway,
        tenancy.directory,
        CATALOGUE,
        events=DynamoWebhookEventStore(Repository(DIRECTORY_TABLE)),
        audit=RecordingAudit(),
    )


def test_billing_recovers_once_stripe_is_configured(tenancy: Tenancy) -> None:
    """A delivery that found Stripe unconfigured is a 503, and the next one after setup is applied."""
    gateway = FakeStripeGateway(webhook_secret=SECRET)
    builds: list[BillingGateway] = []

    def configured_on_second_try() -> BillingGateway:
        """Fail the first build, as before the parameters exist, then answer the fake Stripe.

        Returns:
            The fake gateway.

        Raises:
            StripeNotConfigured: On the first call.
        """
        builds.append(gateway)
        if len(builds) == 1:
            msg = "the Stripe configuration is missing STRIPE_API_KEY"
            raise StripeNotConfigured(msg)
        return gateway

    application = create_app(
        store=tenancy.store,
        directory=tenancy.directory,
        sdk_keys=tenancy.sdk_keys,
        billing=_service(tenancy, LazyStripeGateway(configured_on_second_try)),
    )
    payload = json.dumps(_event("evt_later", "customer.created", {"id": CUSTOMER, "object": "customer"})).encode()
    headers = {STRIPE_SIGNATURE: sign_stripe_payload(payload, SECRET)}
    with TestClient(application) as client:
        early = client.post(WEBHOOK_PATH, content=payload, headers=headers)
        later = client.post(WEBHOOK_PATH, content=payload, headers=headers)

    assert early.status_code == HTTPStatus.SERVICE_UNAVAILABLE
    assert later.status_code == HTTPStatus.OK
    assert later.json()["result"] == "ignored"
