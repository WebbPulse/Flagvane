"""The org billing routes: the plan summary, Stripe Checkout and the customer portal."""

import asyncio
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from http import HTTPStatus

import pytest
from fastapi import Request
from fastapi.testclient import TestClient
from webbpulse.billing.core import BillingState
from webbpulse.billing.metering import UsageBatch
from webbpulse.billing.stripe import BillingService
from webbpulse.dynamodb import Repository
from webbpulse.identity.claims import AuthorizerClaims
from webbpulse.integrations.stripe import BillingGateway, StripeNotConfigured
from webbpulse.tenancy.core import OrgId, OrgRole
from webbpulse.tenancy.store import DynamoWebhookEventStore
from webbpulse.testing import FakeStripeGateway

from app.billing import (
    CATALOGUE,
    FREE_LOOKUP_KEY,
    PRO_EVALUATIONS_LOOKUP_KEY,
    PRO_INCLUDED_EVALUATIONS,
    PRO_LOOKUP_KEY,
    PRODUCT,
    LazyStripeGateway,
    MeteredBillingService,
)
from app.config import get_settings
from app.main import create_app
from app.routes import caller_claims
from app.usage import EVALUATIONS_METER, MonthlyUsage, usage_counter
from tests.conftest import DIRECTORY_TABLE, OUTSIDER, OWNER, TEST_USER_HEADER, Tenancy
from tests.test_billing_webhook import RecordingAudit

CONSOLE_URL = "https://console.flagvane.test/"
PRO_PRICE = "price_pro"
EVALUATIONS_PRICE = "price_evaluations"
CUSTOMER = "cus_existing"


@dataclass(frozen=True)
class Routes:
    """The billing routes under test and the seams behind them.

    Attributes:
        tenancy: The test tables and stores.
        gateway: The fake Stripe the service calls.
        org_id: An org owned by ``OWNER`` with no billing yet.
        client_for: Builds a client authenticated as a user.
    """

    tenancy: Tenancy
    gateway: FakeStripeGateway
    org_id: OrgId
    client_for: Callable[[str], TestClient]

    @property
    def base(self) -> str:
        """The org's billing path.

        Returns:
            ``/v1/orgs/<org_id>/billing``.
        """
        return f"/v1/orgs/{self.org_id}/billing"

    def member(self, user_id: str, role: OrgRole) -> TestClient:
        """Add a user to the org and build a client for them.

        Args:
            user_id: The user.
            role: Their role in the org.

        Returns:
            A client authenticated as the user.
        """
        self.tenancy.add_member(self.org_id, user_id, role)
        return self.client_for(user_id)

    def store_billing(self, state: BillingState) -> None:
        """Write the org's billing state, as the webhook does.

        Args:
            state: The state to store.
        """
        asyncio.run(self.tenancy.directory.put_billing(self.org_id, state.to_item(), event_created=datetime.now(UTC)))


def _header_claims(request: Request) -> AuthorizerClaims:
    """Stand in for the authorizer: the caller is whoever the test header names.

    Args:
        request: The incoming request.

    Returns:
        Claims naming that user.
    """
    return AuthorizerClaims({"sub": request.headers[TEST_USER_HEADER]})


@contextmanager
def _routes(
    monkeypatch: pytest.MonkeyPatch,
    tenancy: Tenancy,
    billing: BillingService,
    gateway: FakeStripeGateway,
    console_url: str | None,
) -> Iterator[Routes]:
    """Build the application over a billing service and yield the routes under test.

    Args:
        monkeypatch: Sets the console URL.
        tenancy: The test tables and stores.
        billing: The billing service the routes use.
        gateway: The fake Stripe behind it.
        console_url: The console URL, or ``None`` to leave it unset.

    Yields:
        The routes under test, its clients closed and settings reset on exit.
    """
    if console_url is None:
        monkeypatch.delenv("IDENTITY_FRONTEND_BASE_URL", raising=False)
    else:
        monkeypatch.setenv("IDENTITY_FRONTEND_BASE_URL", console_url)
    get_settings.cache_clear()
    application = create_app(
        store=tenancy.store, directory=tenancy.directory, sdk_keys=tenancy.sdk_keys, billing=billing
    )
    application.dependency_overrides[caller_claims] = _header_claims
    clients: list[TestClient] = []

    def build(user_id: str) -> TestClient:
        """Build a client authenticated as one user.

        Args:
            user_id: The user the claims name.

        Returns:
            The client.
        """
        client = TestClient(application, headers={TEST_USER_HEADER: user_id})
        clients.append(client)
        return client

    try:
        yield Routes(tenancy, gateway, tenancy.create_org("acme"), build)
    finally:
        for client in clients:
            client.close()
        get_settings.cache_clear()


def _service(tenancy: Tenancy, gateway: BillingGateway) -> BillingService:
    """Build the billing service over a Stripe gateway and the moto directory.

    Args:
        tenancy: The test tables and stores.
        gateway: The Stripe gateway, fake or never configured.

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


@pytest.fixture
def routes(monkeypatch: pytest.MonkeyPatch, tenancy: Tenancy) -> Iterator[Routes]:
    """The billing routes with Stripe and the console URL configured.

    Args:
        monkeypatch: Sets the console URL.
        tenancy: The test tables and stores.

    Yields:
        The routes under test.
    """
    gateway = FakeStripeGateway(prices={PRO_LOOKUP_KEY: PRO_PRICE, PRO_EVALUATIONS_LOOKUP_KEY: EVALUATIONS_PRICE})
    with _routes(monkeypatch, tenancy, _service(tenancy, gateway), gateway, CONSOLE_URL) as built:
        yield built


def _unconfigured() -> BillingGateway:
    """Stand in for the builder while the Stripe parameters are absent.

    Raises:
        StripeNotConfigured: Always.
    """
    msg = "the Stripe parameters are not set"
    raise StripeNotConfigured(msg)


@pytest.fixture
def unconfigured(monkeypatch: pytest.MonkeyPatch, tenancy: Tenancy) -> Iterator[Routes]:
    """The billing routes with the console URL set but no Stripe parameters.

    Args:
        monkeypatch: Sets the console URL.
        tenancy: The test tables and stores.

    Yields:
        The routes under test.
    """
    unbuilt = _service(tenancy, LazyStripeGateway(_unconfigured))
    with _routes(monkeypatch, tenancy, unbuilt, FakeStripeGateway(), CONSOLE_URL) as built:
        yield built


def test_a_new_org_is_on_the_free_plan(routes: Routes) -> None:
    """An org that never subscribed reads as entitled on Free, with its evaluation allowance."""
    response = routes.client_for(OWNER).get(routes.base)

    assert response.status_code == HTTPStatus.OK
    body = response.json()
    assert body["state"] == "entitled"
    assert body["is_free"] is True
    assert body["status"] is None
    assert body["plan"]["lookup_key"] == FREE_LOOKUP_KEY
    assert body["plan"]["name"] == "Free"
    assert body["plan"]["limits"] == [{"meter": "flag.evaluations", "kind": "hard", "included": 1_000_000}]


def test_the_summary_works_without_stripe(unconfigured: Routes) -> None:
    """Reading the plan touches only the directory, so it answers before Stripe is configured."""
    response = unconfigured.client_for(OWNER).get(unconfigured.base)

    assert response.status_code == HTTPStatus.OK
    assert response.json()["is_free"] is True


def test_a_subscribed_org_reads_as_pro(routes: Routes) -> None:
    """The stored subscription shows as Pro with its status and period end."""
    period_end = datetime.now(UTC) + timedelta(days=30)
    routes.store_billing(
        BillingState(
            org_id=routes.org_id,
            stripe_customer_id=CUSTOMER,
            stripe_subscription_id="sub_1",
            plan_lookup_key=PRO_LOOKUP_KEY,
            status="active",
            current_period_end=period_end,
            metered=True,
        )
    )

    body = routes.client_for(OWNER).get(routes.base).json()

    assert body["state"] == "entitled"
    assert body["status"] == "active"
    assert body["is_free"] is False
    assert body["plan"]["lookup_key"] == PRO_LOOKUP_KEY
    assert datetime.fromisoformat(body["current_period_end"]) == period_end


def test_an_unpaid_org_reads_as_lapsed(routes: Routes) -> None:
    """An unpaid subscription does not fall back to Free: the console can show it as lapsed."""
    routes.store_billing(
        BillingState(
            org_id=routes.org_id,
            stripe_customer_id=CUSTOMER,
            stripe_subscription_id="sub_1",
            plan_lookup_key=PRO_LOOKUP_KEY,
            status="unpaid",
        )
    )

    body = routes.client_for(OWNER).get(routes.base).json()

    assert body["state"] == "lapsed"
    assert body["is_free"] is False


@pytest.mark.parametrize("role", ["member", "billing"])
def test_members_who_hold_billing_read_see_the_plan(routes: Routes, role: OrgRole) -> None:
    """Every role with ``billing:read`` reads the summary."""
    assert routes.member("user-reader", role).get(routes.base).status_code == HTTPStatus.OK


def test_a_viewer_cannot_read_billing(routes: Routes) -> None:
    """The viewer role lacks ``billing:read``."""
    response = routes.member("user-viewer", "viewer").get(routes.base)

    assert response.status_code == HTTPStatus.FORBIDDEN


def test_an_outsider_cannot_see_the_org(routes: Routes) -> None:
    """A caller outside the org gets the same 404 as for any other org route."""
    assert routes.client_for(OUTSIDER).get(routes.base).status_code == HTTPStatus.NOT_FOUND


def test_the_owner_starts_a_pro_checkout(routes: Routes) -> None:
    """Checkout buys one Pro plus the metered evaluations price, tagged with the org, returning to the console."""
    response = routes.client_for(OWNER).post(f"{routes.base}/checkout-session", json={"lookup_key": PRO_LOOKUP_KEY})

    assert response.status_code == HTTPStatus.OK
    assert response.json()["url"].startswith("https://checkout.stripe.test/")
    [session] = routes.gateway.checkout_sessions
    assert session["line_items"] == [{"price": PRO_PRICE, "quantity": 1}, {"price": EVALUATIONS_PRICE}]
    assert session["client_reference_id"] == routes.org_id
    assert session["metadata"] == {"org_id": routes.org_id, "product": PRODUCT}
    page = f"https://console.flagvane.test/orgs/{routes.org_id}/billing"
    assert session["success_url"] == f"{page}?checkout=success"
    assert session["cancel_url"] == f"{page}?checkout=cancelled"
    assert session["payment_method_collection"] == "always"


def test_a_billing_member_can_start_checkout(routes: Routes) -> None:
    """The billing role holds ``billing:manage``."""
    response = routes.member("user-billing", "billing").post(
        f"{routes.base}/checkout-session", json={"lookup_key": PRO_LOOKUP_KEY}
    )

    assert response.status_code == HTTPStatus.OK


@pytest.mark.parametrize("role", ["admin", "member", "viewer"])
def test_roles_without_billing_manage_cannot_check_out(routes: Routes, role: OrgRole) -> None:
    """Only owners and billing members may buy a plan."""
    response = routes.member("user-other", role).post(
        f"{routes.base}/checkout-session", json={"lookup_key": PRO_LOOKUP_KEY}
    )

    assert response.status_code == HTTPStatus.FORBIDDEN
    assert routes.gateway.checkout_sessions == []


@pytest.mark.parametrize("lookup_key", [FREE_LOOKUP_KEY, "flag_enterprise_monthly"])
def test_a_free_or_unknown_plan_is_refused(routes: Routes, lookup_key: str) -> None:
    """Free is not sold through Checkout, and an unknown plan is not sold at all."""
    response = routes.client_for(OWNER).post(f"{routes.base}/checkout-session", json={"lookup_key": lookup_key})

    assert response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    assert response.json()["error_code"] == "invalid_plan"
    assert routes.gateway.checkout_sessions == []


@pytest.mark.parametrize(
    "body",
    [
        pytest.param({}, id="missing-plan"),
        pytest.param({"lookup_key": ""}, id="blank-plan"),
        pytest.param({"lookup_key": PRO_LOOKUP_KEY, "seats": 5}, id="unknown-field"),
    ],
)
def test_a_malformed_checkout_body_is_refused(routes: Routes, body: dict[str, object]) -> None:
    """The body names one plan and nothing it does not know."""
    response = routes.client_for(OWNER).post(f"{routes.base}/checkout-session", json=body)

    assert response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    assert routes.gateway.checkout_sessions == []


def test_a_subscribed_org_is_sent_to_the_portal_instead(routes: Routes) -> None:
    """A second Checkout on a live subscription is a 409."""
    routes.store_billing(
        BillingState(
            org_id=routes.org_id,
            stripe_customer_id=CUSTOMER,
            stripe_subscription_id="sub_1",
            plan_lookup_key=PRO_LOOKUP_KEY,
            status="active",
        )
    )

    response = routes.client_for(OWNER).post(f"{routes.base}/checkout-session", json={"lookup_key": PRO_LOOKUP_KEY})

    assert response.status_code == HTTPStatus.CONFLICT
    assert response.json()["error_code"] == "billing_conflict"


def test_checkout_is_unavailable_without_stripe(unconfigured: Routes) -> None:
    """Without the Stripe parameters Checkout is a 503, never a 500."""
    response = unconfigured.client_for(OWNER).post(
        f"{unconfigured.base}/checkout-session", json={"lookup_key": PRO_LOOKUP_KEY}
    )

    assert response.status_code == HTTPStatus.SERVICE_UNAVAILABLE
    assert response.json()["error_code"] == "billing_unavailable"


def test_checkout_is_unavailable_without_a_stripe_price(monkeypatch: pytest.MonkeyPatch, tenancy: Tenancy) -> None:
    """A catalogue Stripe has not been given yet is a 503."""
    gateway = FakeStripeGateway(prices={PRO_LOOKUP_KEY: PRO_PRICE})
    with _routes(monkeypatch, tenancy, _service(tenancy, gateway), gateway, CONSOLE_URL) as routes:
        response = routes.client_for(OWNER).post(f"{routes.base}/checkout-session", json={"lookup_key": PRO_LOOKUP_KEY})

    assert response.status_code == HTTPStatus.SERVICE_UNAVAILABLE
    assert response.json()["error_code"] == "billing_unavailable"
    assert gateway.checkout_sessions == []


@pytest.mark.parametrize("console_url", [None, "http://console.flagvane.test"])
def test_billing_is_unavailable_without_an_https_console(
    monkeypatch: pytest.MonkeyPatch, tenancy: Tenancy, console_url: str | None
) -> None:
    """Stripe only returns to https, so with no https console URL Checkout and the portal are 503s."""
    gateway = FakeStripeGateway(prices={PRO_LOOKUP_KEY: PRO_PRICE, PRO_EVALUATIONS_LOOKUP_KEY: EVALUATIONS_PRICE})
    with _routes(monkeypatch, tenancy, _service(tenancy, gateway), gateway, console_url) as routes:
        routes.store_billing(BillingState(org_id=routes.org_id, stripe_customer_id=CUSTOMER))
        owner = routes.client_for(OWNER)
        checkout = owner.post(f"{routes.base}/checkout-session", json={"lookup_key": PRO_LOOKUP_KEY})
        portal = owner.post(f"{routes.base}/portal-session")

    assert checkout.status_code == HTTPStatus.SERVICE_UNAVAILABLE
    assert checkout.json()["error_code"] == "billing_unavailable"
    assert portal.status_code == HTTPStatus.SERVICE_UNAVAILABLE
    assert gateway.checkout_sessions == []
    assert gateway.portal_sessions == []


def test_the_portal_needs_a_billing_account(routes: Routes) -> None:
    """An org that never went through Checkout has no customer to manage: 409."""
    response = routes.client_for(OWNER).post(f"{routes.base}/portal-session")

    assert response.status_code == HTTPStatus.CONFLICT
    assert response.json()["error_code"] == "billing_conflict"
    assert routes.gateway.portal_sessions == []


def test_the_owner_opens_the_portal_after_checkout(routes: Routes) -> None:
    """Checkout creates the customer, and the portal opens on it and returns to the billing page."""
    owner = routes.client_for(OWNER)
    owner.post(f"{routes.base}/checkout-session", json={"lookup_key": PRO_LOOKUP_KEY})
    [session] = routes.gateway.checkout_sessions
    routes.store_billing(BillingState(org_id=routes.org_id, stripe_customer_id=session["customer"]))

    response = owner.post(f"{routes.base}/portal-session")

    assert response.status_code == HTTPStatus.OK
    assert response.json()["url"].startswith("https://billing.stripe.test/")
    [portal] = routes.gateway.portal_sessions
    assert portal["customer"] == session["customer"]
    assert portal["return_url"] == f"https://console.flagvane.test/orgs/{routes.org_id}/billing"


def test_a_member_cannot_open_the_portal(routes: Routes) -> None:
    """The portal needs ``billing:manage`` too."""
    routes.store_billing(BillingState(org_id=routes.org_id, stripe_customer_id=CUSTOMER))

    response = routes.member("user-member", "member").post(f"{routes.base}/portal-session")

    assert response.status_code == HTTPStatus.FORBIDDEN
    assert routes.gateway.portal_sessions == []


def test_the_portal_is_unavailable_without_stripe(unconfigured: Routes) -> None:
    """Without the Stripe parameters the portal is a 503."""
    unconfigured.store_billing(BillingState(org_id=unconfigured.org_id, stripe_customer_id=CUSTOMER))

    response = unconfigured.client_for(OWNER).post(f"{unconfigured.base}/portal-session")

    assert response.status_code == HTTPStatus.SERVICE_UNAVAILABLE
    assert response.json()["error_code"] == "billing_unavailable"


def test_the_org_routes_live_under_v1_and_the_webhook_does_not(routes: Routes) -> None:
    """The org routes sit inside the JWT-authorized ``/v1/orgs`` tree; Stripe's webhook stays where it posts."""
    paths = routes.client_for(OWNER).get("/openapi.json").json()["paths"]

    assert "get" in paths["/v1/orgs/{org_id}/billing"]
    assert "post" in paths["/v1/orgs/{org_id}/billing/checkout-session"]
    assert "post" in paths["/v1/orgs/{org_id}/billing/portal-session"]
    assert "/orgs/{org_id}/billing" not in paths
    assert "post" in paths["/billing/stripe/webhook"]
    assert "/v1/billing/stripe/webhook" not in paths


def test_the_unprefixed_org_route_is_not_served(routes: Routes) -> None:
    """Only the ``/v1`` path answers, so no billing route escapes the authorizer."""
    response = routes.client_for(OWNER).get(f"/orgs/{routes.org_id}/billing")

    assert response.status_code == HTTPStatus.NOT_FOUND


def test_checkout_without_a_console_creates_no_stripe_customer(
    monkeypatch: pytest.MonkeyPatch, tenancy: Tenancy
) -> None:
    """A Checkout refused for want of a console URL leaves Stripe untouched."""
    gateway = FakeStripeGateway(prices={PRO_LOOKUP_KEY: PRO_PRICE, PRO_EVALUATIONS_LOOKUP_KEY: EVALUATIONS_PRICE})
    with _routes(monkeypatch, tenancy, _service(tenancy, gateway), gateway, None) as routes:
        response = routes.client_for(OWNER).post(f"{routes.base}/checkout-session", json={"lookup_key": PRO_LOOKUP_KEY})

    assert response.status_code == HTTPStatus.SERVICE_UNAVAILABLE
    assert gateway.customer_creates == 0
    assert gateway.checkout_sessions == []


def test_more_than_one_pro_is_refused_before_stripe(routes: Routes) -> None:
    """Pro is priced per org, so a Checkout for two is a 422 and touches no Stripe customer."""
    response = routes.client_for(OWNER).post(
        f"{routes.base}/checkout-session", json={"lookup_key": PRO_LOOKUP_KEY, "quantity": 2}
    )

    assert response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    assert response.json()["error_code"] == "invalid_plan"
    assert routes.gateway.customer_creates == 0
    assert routes.gateway.checkout_sessions == []


def _metered_service(tenancy: Tenancy, gateway: BillingGateway) -> MeteredBillingService:
    """Build the billing service whose summary reads the evaluation counters.

    Args:
        tenancy: The test tables and stores.
        gateway: The Stripe gateway, fake or never configured.

    Returns:
        The billing service.
    """
    return MeteredBillingService(
        gateway,
        tenancy.directory,
        CATALOGUE,
        events=DynamoWebhookEventStore(Repository(DIRECTORY_TABLE)),
        audit=RecordingAudit(),
        usage=MonthlyUsage(usage_counter(tenancy.flags)),
    )


def _count(routes: Routes, evaluations: int) -> None:
    """Count evaluations for the org this hour, as a flush from the evaluate route does.

    Args:
        routes: The routes under test, naming the org.
        evaluations: How many evaluations to count.
    """
    batch = UsageBatch(
        org_id=routes.org_id,
        meter=EVALUATIONS_METER,
        batch_id="test:1",
        value=evaluations,
        event_count=evaluations,
        window_start=datetime.now(UTC).replace(minute=0, second=0, microsecond=0),
    )
    asyncio.run(usage_counter(routes.tenancy.flags).add(batch))


def _next_month_start() -> datetime:
    """Return midnight UTC on the first of next month.

    Returns:
        The current usage period's end.
    """
    now = datetime.now(UTC)
    return datetime(now.year + now.month // 12, now.month % 12 + 1, 1, tzinfo=UTC)


@pytest.fixture
def metered(monkeypatch: pytest.MonkeyPatch, tenancy: Tenancy) -> Iterator[Routes]:
    """The billing routes with Stripe, the console URL and usage configured.

    Args:
        monkeypatch: Sets the console URL.
        tenancy: The test tables and stores.

    Yields:
        The routes under test.
    """
    gateway = FakeStripeGateway(prices={PRO_LOOKUP_KEY: PRO_PRICE, PRO_EVALUATIONS_LOOKUP_KEY: EVALUATIONS_PRICE})
    with _routes(monkeypatch, tenancy, _metered_service(tenancy, gateway), gateway, CONSOLE_URL) as built:
        yield built


def test_the_summary_shows_this_months_evaluations(metered: Routes) -> None:
    """A Free org sees its evaluations this month against the 1M allowance, ending at the month's end."""
    _count(metered, 1234)

    response = metered.client_for(OWNER).get(metered.base)

    assert response.status_code == HTTPStatus.OK
    (usage,) = response.json()["usage"]
    assert usage["meter"] == "flag.evaluations"
    assert usage["used"] == 1234
    assert usage["included"] == 1_000_000
    assert datetime.fromisoformat(usage["period_end"]) == _next_month_start()


def test_a_pro_org_sees_the_pro_allowance(metered: Routes) -> None:
    """A Pro org's usage is measured against the 10M evaluations Pro includes."""
    metered.store_billing(
        BillingState(
            org_id=metered.org_id,
            stripe_customer_id="cus_1",
            plan_lookup_key=PRO_LOOKUP_KEY,
            status="active",
            current_period_end=datetime.now(UTC) + timedelta(days=30),
        )
    )
    _count(metered, 5)

    response = metered.client_for(OWNER).get(metered.base)

    assert response.status_code == HTTPStatus.OK
    assert response.json()["usage"][0]["included"] == PRO_INCLUDED_EVALUATIONS


def test_usage_shows_without_stripe_or_a_console_url(monkeypatch: pytest.MonkeyPatch, tenancy: Tenancy) -> None:
    """Usage reads only DynamoDB, so it shows before Stripe or the console URL are configured."""
    service = _metered_service(tenancy, LazyStripeGateway(_unconfigured))
    with _routes(monkeypatch, tenancy, service, FakeStripeGateway(), None) as routes:
        _count(routes, 9)
        response = routes.client_for(OWNER).get(routes.base)

    assert response.status_code == HTTPStatus.OK
    assert response.json()["usage"][0]["used"] == 9
