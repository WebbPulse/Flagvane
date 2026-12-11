"""Tests for evaluation metering: counting ``POST /v1/evaluate`` per org and reading the month back."""

import asyncio
from collections.abc import Callable
from datetime import UTC, datetime
from http import HTTPStatus
from typing import Final

import pytest
from botocore.exceptions import ClientError
from fastapi import FastAPI
from fastapi.testclient import TestClient
from webbpulse.billing.metering import UsageBatch, usage_period
from webbpulse.tenancy.core import OrgId, new_org_id

from app.billing import CATALOGUE, EVALUATIONS_METER, FREE_EVALUATIONS_PER_MONTH, FREE_LOOKUP_KEY
from app.usage import METER_STATE, EvaluationMeter, MonthlyUsage, usage_counter
from tests.conftest import OWNER, Tenancy
from tests.test_evaluation import EVALUATE, TARGETING, Seeded

WINDOW: Final = 60


class ManualClock:
    """A monotonic clock the test moves by hand."""

    def __init__(self) -> None:
        """Start at zero."""
        self.now = 0.0

    def __call__(self) -> float:
        """Return the current reading.

        Returns:
            Seconds since the test started.
        """
        return self.now


class FailingOnceSink:
    """A batch sink whose first write fails, as DynamoDB does when throttled, and then records."""

    def __init__(self) -> None:
        """Start with no batches and the failure armed."""
        self.batches: list[UsageBatch] = []
        self.failed = False

    async def add(self, batch: UsageBatch) -> bool:
        """Fail the first write, then record each new batch id once.

        Args:
            batch: The batch to count.

        Returns:
            Whether the batch id was new.

        Raises:
            ClientError: On the first write.
        """
        if not self.failed:
            self.failed = True
            raise ClientError({"Error": {"Code": "ThrottlingException", "Message": "slow down"}}, "UpdateItem")
        if any(seen.batch_id == batch.batch_id for seen in self.batches):
            return False
        self.batches.append(batch)
        return True


def _month_total(tenancy: Tenancy, org_id: OrgId) -> int:
    """Read an org's evaluations this month straight from the counters.

    Args:
        tenancy: The test tables.
        org_id: The org.

    Returns:
        The month's total.
    """
    counter = usage_counter(tenancy.flags)
    return asyncio.run(counter.total(org_id, EVALUATIONS_METER, usage_period(datetime.now(UTC))))


@pytest.fixture
def clock(application: FastAPI, tenancy: Tenancy) -> ManualClock:
    """Swap the application's meter for one on a clock the test moves.

    Args:
        application: The application under test.
        tenancy: The test tables.

    Returns:
        The meter's clock.
    """
    manual = ManualClock()
    meter = EvaluationMeter(usage_counter(tenancy.flags), source="test", max_window_seconds=WINDOW, clock=manual)
    setattr(application.state, METER_STATE, meter)
    return manual


def _evaluate(sdk: TestClient, secret: str) -> None:
    """Evaluate the seeded flag once.

    Args:
        sdk: A client with no user session.
        secret: A server SDK key.
    """
    response = sdk.post(
        EVALUATE,
        json={"flag_key": "checkout", "context": {"targetingKey": "u-1"}},
        headers={"Authorization": f"Bearer {secret}"},
    )
    assert response.status_code == HTTPStatus.OK, response.text


def test_evaluations_are_counted_for_the_org_once_the_window_passes(
    application: FastAPI, tenancy: Tenancy, client_for: Callable[[str], TestClient], clock: ManualClock
) -> None:
    """Evaluations wait in process, then the first one after the window flushes them all to the org's month."""
    seeded = Seeded(client_for(OWNER), tenancy.create_org("acme"))
    seeded.flag("checkout", TARGETING)
    other = tenancy.create_org("globex")
    secret = seeded.key()
    sdk = TestClient(application)

    _evaluate(sdk, secret)
    _evaluate(sdk, secret)
    assert _month_total(tenancy, seeded.org) == 0

    clock.now = WINDOW
    _evaluate(sdk, secret)

    assert _month_total(tenancy, seeded.org) == 3
    assert _month_total(tenancy, other) == 0


def test_a_failed_flush_is_kept_and_written_once_by_the_next() -> None:
    """A DynamoDB failure loses no evaluations and never fails the caller; the retry counts them once."""
    sink = FailingOnceSink()
    manual = ManualClock()
    meter = EvaluationMeter(sink, source="test", max_window_seconds=WINDOW, clock=manual)
    org = new_org_id()

    async def run() -> None:
        """Count, fail a flush, count more, then retry the failed batch and flush the new count."""
        meter.record(org, 2)
        manual.now = WINDOW
        assert await meter.flush_if_due() == ()
        meter.record(org)
        await meter.flush()
        await meter.flush()

    asyncio.run(run())

    assert sum(batch.value for batch in sink.batches) == 3
    assert len({batch.batch_id for batch in sink.batches}) == len(sink.batches)


def test_nothing_is_flushed_before_the_window() -> None:
    """A flush is not due while the first evaluation is younger than the window."""
    sink = FailingOnceSink()
    sink.failed = True
    manual = ManualClock()
    meter = EvaluationMeter(sink, source="test", max_window_seconds=WINDOW, clock=manual)
    meter.record(new_org_id())
    manual.now = WINDOW - 1

    assert asyncio.run(meter.flush_if_due()) == ()
    assert sink.batches == []


def test_usage_reads_the_month_against_the_free_allowance(tenancy: Tenancy) -> None:
    """The usage line carries the month's count, the Free allowance and the next month's start."""
    org = tenancy.create_org("acme")
    december = datetime(2026, 12, 15, 9, 30, tzinfo=UTC)
    counter = usage_counter(tenancy.flags, clock=lambda: december)
    batch = UsageBatch(
        org_id=org,
        meter=EVALUATIONS_METER,
        batch_id="test:1",
        value=42,
        event_count=42,
        window_start=december.replace(minute=0),
    )
    asyncio.run(counter.add(batch))
    free = CATALOGUE.plan(FREE_LOOKUP_KEY)

    (line,) = asyncio.run(MonthlyUsage(counter, clock=lambda: december)(org, free))

    assert line.meter == EVALUATIONS_METER
    assert line.used == 42
    assert line.included == FREE_EVALUATIONS_PER_MONTH
    assert line.period_end == datetime(2027, 1, 1, tzinfo=UTC)


def test_usage_without_a_plan_has_no_allowance(tenancy: Tenancy) -> None:
    """An org entitled to no plan still sees its count, with no allowance."""
    org = tenancy.create_org("acme")

    (line,) = asyncio.run(MonthlyUsage(usage_counter(tenancy.flags))(org, None))

    assert line.used == 0
    assert line.included is None
