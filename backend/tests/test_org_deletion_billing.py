"""``DELETE /v1/orgs/{org_id}`` ends the org's Stripe billing first, or refuses to delete it."""

import asyncio
import json
import logging
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from http import HTTPStatus
from typing import override

import boto3
import pytest
import stripe
from botocore.exceptions import ClientError
from fastapi.testclient import TestClient
from httpx2 import Response
from webbpulse.billing.core import BillingState
from webbpulse.billing.stripe import CUSTOMER_OWNER_KEY, BillingService
from webbpulse.dynamodb import Repository
from webbpulse.integrations.stripe import BillingGateway, StripeNotConfigured
from webbpulse.tenancy.core import OrgId
from webbpulse.tenancy.crypto import PooledKeyProvider, TenantKeyring
from webbpulse.tenancy.lifecycle import provision_org_key
from webbpulse.tenancy.store import DynamoKekStore, DynamoWebhookEventStore
from webbpulse.testing import FakeStripeGateway, create_table, sign_stripe_payload

from app.billing import (
    CATALOGUE,
    PRO_LOOKUP_KEY,
    PRODUCT,
    WEBHOOK_PATH,
    LazyStripeGateway,
    LoggedAuditSink,
    StripeUnreadableError,
    build_stripe_gateway,
)
from app.erasure import OrgEraser
from app.main import create_app
from app.org_deletion import PRODUCT as KEYRING_PRODUCT
from app.org_deletion import Boto3Kms
from app.routes import caller_claims
from tests.conftest import DIRECTORY_TABLE, OUTSIDER, OWNER, TEST_USER_HEADER, Tenancy, _test_claims

KEK_TABLE = "flagvane-test-billing-keks"
SECRET = "whsec_test_signing_secret"  # noqa: S105


class ScriptedStripe(FakeStripeGateway):
    """The fake Stripe, whose cancels a test can watch or make fail.

    Attributes:
        failure: What the next cancels raise, or None to cancel.
        on_cancel: Called as each cancel starts.
    """

    def __init__(self) -> None:
        """Start with no failure and nothing to call."""
        super().__init__(webhook_secret=SECRET)
        self.failure: Exception | None = None
        self.on_cancel: Callable[[], None] = lambda: None

    @override
    def cancel_subscriptions(self, customer_id: str) -> list[str]:
        """Cancel the customer's subscriptions, or raise the scripted failure.

        Args:
            customer_id: The customer.

        Returns:
            The ids cancelled.
        """
        self.on_cancel()
        if self.failure is not None:
            raise self.failure
        return super().cancel_subscriptions(customer_id)


@dataclass
class Deletion:
    """The deletion route under test and the seams behind it.

    Attributes:
        tenancy: The test tables and stores.
        keyring: The keyring holding the orgs' KEKs.
        gateway: The fake Stripe.
        clients: Every client built, closed by the fixture.
    """

    tenancy: Tenancy
    keyring: TenantKeyring
    gateway: ScriptedStripe
    clients: list[TestClient] = field(default_factory=list)

    def client(self, user_id: str = OWNER, *, gateway: BillingGateway | None = None) -> TestClient:
        """Build a client for an application billing through a gateway.

        Args:
            user_id: The authenticated user.
            gateway: The gateway, defaulting to the fake Stripe.

        Returns:
            The client.
        """
        service = BillingService(
            gateway or self.gateway,
            self.tenancy.directory,
            CATALOGUE,
            events=DynamoWebhookEventStore(Repository(DIRECTORY_TABLE)),
            audit=LoggedAuditSink(),
        )
        application = create_app(
            store=self.tenancy.store,
            directory=self.tenancy.directory,
            sdk_keys=self.tenancy.sdk_keys,
            billing=service,
            keyring=self.keyring,
            eraser=OrgEraser(flags=self.tenancy.flags, sdk_keys=self.tenancy.sdk_keys._repo),
        )
        application.dependency_overrides[caller_claims] = _test_claims
        client = TestClient(application, headers={TEST_USER_HEADER: user_id})
        self.clients.append(client)
        return client

    def org(self) -> OrgId:
        """Create an active org with a KEK and no billing.

        Returns:
            The org's id.
        """
        org_id = self.tenancy.create_org("doomed")
        asyncio.run(provision_org_key(org_id, directory=self.tenancy.directory, keyring=self.keyring))
        asyncio.run(self.tenancy.directory.set_status(org_id, "active"))
        return org_id

    def subscribe(self, org_id: OrgId, *, status: str = "active") -> str:
        """Give an org a linked customer with one Pro subscription, as a finished Checkout does.

        Args:
            org_id: The org.
            status: The subscription's Stripe status.

        Returns:
            The subscription id.
        """
        customer = self.gateway.ensure_customer(owner_key=CUSTOMER_OWNER_KEY, owner_id=org_id)
        metadata = {"product": PRODUCT, "org_id": org_id}
        subscription = self.gateway.add_subscription(
            customer, status=status, lookup_key=PRO_LOOKUP_KEY, metadata=metadata
        )
        self.record_customer(org_id, customer)
        return str(subscription["id"])

    def record_customer(self, org_id: OrgId, customer: str) -> None:
        """Store a customer on the org and in its billing state.

        Args:
            org_id: The org.
            customer: The Stripe customer id.
        """
        directory = self.tenancy.directory
        asyncio.run(directory.link_external(org_id, "stripe_customer", customer))
        state = BillingState(org_id=org_id, stripe_customer_id=customer)
        asyncio.run(directory.put_billing(org_id, state.to_item(), event_created=datetime.now(UTC)))

    def org_status(self, org_id: OrgId) -> str:
        """Read an org's lifecycle status.

        Args:
            org_id: The org.

        Returns:
            The status.
        """
        org = asyncio.run(self.tenancy.directory.get_org(org_id))
        assert org is not None
        return org.status


@pytest.fixture
def deletion(tenancy: Tenancy) -> Iterator[Deletion]:
    """The deletion route over the fake Stripe.

    Args:
        tenancy: The test tables and stores.

    Yields:
        The route and its seams.
    """
    create_table(boto3.resource("dynamodb", region_name="us-west-2"), KEK_TABLE, range_key="sk")
    cmk = boto3.client("kms", region_name="us-west-2").create_key()["KeyMetadata"]["Arn"]
    provider = PooledKeyProvider(
        Boto3Kms(), DynamoKekStore(Repository(KEK_TABLE)), product=KEYRING_PRODUCT, cmk_arn=cmk
    )
    seams = Deletion(tenancy, TenantKeyring(provider, product=KEYRING_PRODUCT, s3_cmk_arn=cmk), ScriptedStripe())
    yield seams
    for client in seams.clients:
        client.close()


def _refused(response: Response) -> bool:
    """Whether a deletion was refused because billing could not be ended.

    Args:
        response: The deletion's response.

    Returns:
        True for 503 ``subscription_cancel_failed``.
    """
    return (
        response.status_code == HTTPStatus.SERVICE_UNAVAILABLE
        and response.json()["error_code"] == "subscription_cancel_failed"
    )


@pytest.mark.parametrize("status", ["active", "trialing", "past_due", "unpaid"])
def test_a_live_subscription_is_cancelled_before_the_org_is_deleted(
    deletion: Deletion, caplog: pytest.LogCaptureFixture, status: str
) -> None:
    org = deletion.org()
    subscription = deletion.subscribe(org, status=status)
    seen: list[str] = []
    deletion.gateway.on_cancel = lambda: seen.append(deletion.org_status(org))

    with caplog.at_level(logging.INFO, logger="app.billing"):
        response = deletion.client().delete(f"/v1/orgs/{org}")

    assert response.status_code == HTTPStatus.OK
    assert seen == ["active"]
    assert deletion.gateway.subscriptions[subscription]["status"] == "canceled"
    assert deletion.org_status(org) == "deleted"
    [event] = [r for r in caplog.records if getattr(r, "action", None) == "billing.subscription_cancelled"]
    assert (getattr(event, "target", None), getattr(event, "actor", None)) == (subscription, OWNER)


def test_a_checkout_whose_webhook_has_not_arrived_is_cancelled(deletion: Deletion) -> None:
    org = deletion.org()
    customer = deletion.gateway.ensure_customer(owner_key=CUSTOMER_OWNER_KEY, owner_id=org)
    subscription = deletion.gateway.add_subscription(customer)["id"]

    assert deletion.client().delete(f"/v1/orgs/{org}").status_code == HTTPStatus.OK
    assert deletion.gateway.subscriptions[subscription]["status"] == "canceled"


def test_a_stripe_failure_leaves_the_org_intact_and_a_retry_deletes_it(deletion: Deletion) -> None:
    org = deletion.org()
    subscription = deletion.subscribe(org)
    owner = deletion.client()
    deletion.gateway.failure = stripe.APIConnectionError("unreachable")

    assert _refused(owner.delete(f"/v1/orgs/{org}"))
    assert deletion.org_status(org) == "active"
    assert owner.get(f"/v1/orgs/{org}/projects").status_code == HTTPStatus.OK

    deletion.gateway.failure = None
    assert owner.delete(f"/v1/orgs/{org}").status_code == HTTPStatus.OK
    assert deletion.gateway.subscriptions[subscription]["status"] == "canceled"
    assert deletion.org_status(org) == "deleted"


def test_an_already_cancelled_subscription_does_not_stop_the_deletion(deletion: Deletion) -> None:
    org = deletion.org()
    deletion.subscribe(org, status="canceled")

    assert deletion.client().delete(f"/v1/orgs/{org}").status_code == HTTPStatus.OK


@pytest.mark.parametrize(("param", "deleted"), [("customer", True), ("id", False)])
def test_only_a_missing_customer_counts_as_nothing_to_cancel(deletion: Deletion, param: str, *, deleted: bool) -> None:
    org = deletion.org()
    deletion.record_customer(org, "cus_gone")
    deletion.gateway.failure = stripe.InvalidRequestError("No such object", param, code="resource_missing")

    response = deletion.client().delete(f"/v1/orgs/{org}")

    assert (response.status_code == HTTPStatus.OK) is deleted
    assert _refused(response) is not deleted
    assert deletion.org_status(org) == ("deleted" if deleted else "active")


def test_an_org_that_never_bought_a_plan_is_deleted_without_a_cancel(deletion: Deletion) -> None:
    org = deletion.org()
    other = deletion.tenancy.create_org("bystander")
    kept = deletion.subscribe(other)
    cancels: list[str] = []
    deletion.gateway.on_cancel = lambda: cancels.append("cancel")

    assert deletion.client().delete(f"/v1/orgs/{org}").status_code == HTTPStatus.OK
    assert cancels == []
    assert deletion.gateway.subscriptions[kept]["status"] == "active"


@pytest.mark.parametrize(
    ("error", "recorded", "deleted"),
    [
        (StripeNotConfigured("unset"), False, True),
        (StripeNotConfigured("unset"), True, False),
        (StripeUnreadableError("throttled"), False, False),
    ],
)
def test_without_stripe_only_an_org_that_cannot_have_billing_is_deleted(
    deletion: Deletion, error: StripeNotConfigured, *, recorded: bool, deleted: bool
) -> None:
    org = deletion.org()
    if recorded:
        deletion.record_customer(org, "cus_recorded")

    def unavailable() -> BillingGateway:
        """Fail to build the gateway."""
        raise error

    response = deletion.client(gateway=LazyStripeGateway(unavailable)).delete(f"/v1/orgs/{org}")

    assert (response.status_code == HTTPStatus.OK) is deleted
    assert _refused(response) is not deleted
    assert deletion.org_status(org) == ("deleted" if deleted else "active")


def test_a_caller_who_may_not_delete_the_org_cancels_nothing(deletion: Deletion) -> None:
    org = deletion.org()
    subscription = deletion.subscribe(org)
    deletion.tenancy.add_member(org, OUTSIDER, "admin")

    assert deletion.client(OUTSIDER).delete(f"/v1/orgs/{org}").status_code == HTTPStatus.FORBIDDEN
    assert deletion.gateway.subscriptions[subscription]["status"] == "active"


def test_the_cancellation_webhook_is_acknowledged_once_the_org_is_gone(deletion: Deletion) -> None:
    org = deletion.org()
    subscription = deletion.subscribe(org)
    client = deletion.client()
    assert client.delete(f"/v1/orgs/{org}").status_code == HTTPStatus.OK
    event = {
        "id": "evt_after_deletion",
        "object": "event",
        "type": "customer.subscription.deleted",
        "created": int(time.time()),
        "livemode": False,
        "data": {"object": deletion.gateway.retrieve_subscription(subscription)},
    }
    payload = json.dumps(event).encode()

    response = client.post(
        WEBHOOK_PATH, content=payload, headers={"Stripe-Signature": sign_stripe_payload(payload, SECRET)}
    )

    assert response.status_code == HTTPStatus.OK
    assert deletion.org_status(org) == "deleted"


@pytest.mark.parametrize(("code", "unreadable"), [("ParameterNotFound", False), ("ThrottlingException", True)])
def test_a_failed_parameter_read_is_told_apart_from_a_missing_parameter(
    monkeypatch: pytest.MonkeyPatch, code: str, *, unreadable: bool
) -> None:
    def fail() -> None:
        """Fail as SSM does."""
        raise ClientError({"Error": {"Code": code, "Message": "refused"}}, "GetParameter")

    monkeypatch.setattr("app.billing.load_billing_stripe_settings", fail)

    with pytest.raises(StripeNotConfigured) as raised:
        build_stripe_gateway()

    assert isinstance(raised.value, StripeUnreadableError) is unreadable
