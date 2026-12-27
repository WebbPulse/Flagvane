"""Tests for the usage reporter: counted evaluations go to Stripe once per org and hour."""

import asyncio
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Final

import pytest
from webbpulse.billing.core import BillingState
from webbpulse.billing.metering import MeteringRuntime, UsageBatch
from webbpulse.billing.stripe import API_KEY_PARAMETER_ENV, WEBHOOK_SECRET_PARAMETER_ENV
from webbpulse.integrations.stripe import StripeNotConfigured
from webbpulse.tenancy.core import OrgId

from app import usage_reporter
from app.billing import PRO_LOOKUP_KEY
from app.usage import EVALUATIONS_EVENT_NAME, EVALUATIONS_METER, METERS, usage_counter
from app.usage_reporter import report_usage
from tests.conftest import Tenancy

HOUR: Final = datetime(2026, 12, 10, 14, tzinfo=UTC)
RUN_AT: Final = HOUR + timedelta(hours=1, minutes=15)
CUSTOMER: Final = "cus_acme"


@dataclass(frozen=True)
class MeterEvent:
    """One meter event the fake Stripe received.

    Attributes:
        event_name: The meter's event name.
        customer_id: The Stripe customer.
        value: The usage value.
        identifier: The identifier Stripe deduplicates on.
        timestamp: When the usage happened.
    """

    event_name: str
    customer_id: str
    value: int
    identifier: str
    timestamp: datetime


@dataclass
class FakeMeterEvents:
    """A Stripe meter event API that records what it is sent."""

    events: list[MeterEvent] = field(default_factory=list)

    def send_meter_event(
        self, *, event_name: str, customer_id: str, value: int, identifier: str, timestamp: datetime
    ) -> None:
        """Record a meter event.

        Args:
            event_name: The meter's event name.
            customer_id: The Stripe customer.
            value: The usage value.
            identifier: The identifier Stripe deduplicates on.
            timestamp: When the usage happened.
        """
        self.events.append(MeterEvent(event_name, customer_id, value, identifier, timestamp))

    def meter_event_total(self, *, event_name: str, customer_id: str, start: datetime, end: datetime) -> int:
        """Sum the recorded events in a range.

        Args:
            event_name: The meter's event name.
            customer_id: The Stripe customer.
            start: The range's start.
            end: The range's end.

        Returns:
            The summed value.
        """
        return sum(
            event.value
            for event in self.events
            if event.event_name == event_name and event.customer_id == customer_id and start <= event.timestamp < end
        )


@dataclass(frozen=True)
class Reporter:
    """The reporter's runtime over the test tables, and the fake Stripe behind it.

    Attributes:
        tenancy: The test tables.
        stripe: The fake meter event API.
        runtime: The reporter's dependencies, on a clock fixed at ``RUN_AT``.
    """

    tenancy: Tenancy
    stripe: FakeMeterEvents
    runtime: MeteringRuntime

    def count(self, org_id: OrgId, evaluations: int) -> None:
        """Count evaluations for an org in ``HOUR``.

        Args:
            org_id: The org.
            evaluations: How many.
        """
        batch = UsageBatch(
            org_id=org_id,
            meter=EVALUATIONS_METER,
            batch_id=f"test:{org_id}:{evaluations}",
            value=evaluations,
            event_count=evaluations,
            window_start=HOUR,
        )
        asyncio.run(self.runtime.counter.add(batch))

    def subscribe(self, org_id: OrgId) -> None:
        """Put an org on Pro with a Stripe customer and list it as metered, as the webhook does.

        Args:
            org_id: The org.
        """
        state = BillingState(
            org_id=org_id,
            stripe_customer_id=CUSTOMER,
            plan_lookup_key=PRO_LOOKUP_KEY,
            status="active",
            metered=True,
        )
        directory = self.tenancy.directory
        asyncio.run(directory.put_billing(org_id, state.to_item(), event_created=RUN_AT))
        asyncio.run(directory.set_metered(org_id, metered=True))

    def run(self) -> int:
        """Run the reporter once.

        Returns:
            How many meter events the run sent.
        """
        summary = asyncio.run(report_usage({}, lambda: self.runtime))
        assert summary is not None
        return summary.sent


@pytest.fixture
def reporter(tenancy: Tenancy) -> Reporter:
    """The reporter over the moto tables, run at a quarter past the hour after ``HOUR``.

    Args:
        tenancy: The test tables.

    Returns:
        The reporter.
    """
    stripe = FakeMeterEvents()
    runtime = MeteringRuntime(
        counter=usage_counter(tenancy.flags, clock=lambda: RUN_AT),
        directory=tenancy.directory,
        gateway=stripe,
        meters=METERS,
        clock=lambda: RUN_AT,
        metrics_enabled=False,
    )
    return Reporter(tenancy, stripe, runtime)


def test_a_metered_orgs_hour_is_sent_once(reporter: Reporter) -> None:
    """The hour's count goes to the org's customer on the flag_evaluations meter, and a re-run sends nothing."""
    org_id = reporter.tenancy.create_org("acme")
    reporter.subscribe(org_id)
    reporter.count(org_id, 1500)

    assert reporter.run() == 1
    assert reporter.run() == 0

    assert reporter.stripe.events == [
        MeterEvent(
            event_name=EVALUATIONS_EVENT_NAME,
            customer_id=CUSTOMER,
            value=1500,
            identifier=f"{org_id}:{EVALUATIONS_METER}:2026-12-10T14:00:00Z",
            timestamp=HOUR,
        )
    ]


def test_a_free_org_is_never_sent(reporter: Reporter) -> None:
    """An org without a metered subscription is counted but not billed."""
    org_id = reporter.tenancy.create_org("acme")
    reporter.count(org_id, 10)

    assert reporter.run() == 0
    assert reporter.stripe.events == []


def test_the_reporter_does_nothing_until_stripe_is_configured() -> None:
    """Without the Stripe parameters the run returns no summary instead of failing."""

    def unconfigured() -> MeteringRuntime:
        """Stand in for the runtime builder while the Stripe parameters are absent.

        Raises:
            StripeNotConfigured: Always.
        """
        msg = "the Stripe parameters are not set"
        raise StripeNotConfigured(msg)

    assert asyncio.run(report_usage({}, unconfigured)) is None


def test_the_handler_answers_unconfigured_without_stripe(monkeypatch: pytest.MonkeyPatch) -> None:
    """The Lambda handler succeeds and says so while Stripe is not configured."""

    def unconfigured() -> MeteringRuntime:
        """Stand in for the deployed runtime while the Stripe parameters are absent.

        Raises:
            StripeNotConfigured: Always.
        """
        msg = "the Stripe parameters are not set"
        raise StripeNotConfigured(msg)

    monkeypatch.setattr(usage_reporter, "deployed_runtime", unconfigured)

    assert usage_reporter.handler({}, None) == {"configured": False}


@dataclass
class RecordingSsm:
    """An SSM client answering every parameter with a test Stripe key and recording each read."""

    names: list[str] = field(default_factory=list)

    def get_parameter(self, *, Name: str, WithDecryption: bool) -> Mapping[str, object]:  # noqa: N803
        """Record the read and answer a test key.

        Args:
            Name: The parameter name.
            WithDecryption: Whether the value is decrypted.

        Returns:
            The parameter, as boto3 answers it.
        """
        assert WithDecryption
        self.names.append(Name)
        return {"Parameter": {"Value": "sk_test_reporter"}}


def test_the_reporter_reads_only_the_stripe_api_key() -> None:
    """The reporter never reads the webhook signing secret, even though its environment names it."""
    ssm = RecordingSsm()
    environ = {
        API_KEY_PARAMETER_ENV: "/flagvane/stripe/api-key",
        WEBHOOK_SECRET_PARAMETER_ENV: "/flagvane/stripe/webhook-secret",
    }

    usage_reporter.build_meter_gateway(environ=environ, ssm_client=ssm)

    assert ssm.names == ["/flagvane/stripe/api-key"]
