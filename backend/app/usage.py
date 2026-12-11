"""Counting each org's flag evaluations, and reading this month's count back for the billing page.

Every evaluation an SDK key asks the API for (``POST /v1/evaluate``) adds one to the org's
``flag.evaluations`` meter. Counting never waits on DynamoDB: `EvaluationMeter.record` adds to an
in-process `UsageAggregator`, and a background task after the response flushes it once a minute
as one conditional ``UpdateItem`` per org on the org's hourly counter in the flags table, keyed
``<org_id>#USAGE#<YYYY-MM>`` / ``COUNT#flag.evaluations#<hour>``. A failed flush keeps its batches
and retries them with the same batch ids, which the counter refuses to count twice.

The hourly counters are what ``app.usage_reporter`` sends to Stripe and what `MonthlyUsage` sums
for ``GET /v1/orgs/{org_id}/billing``. Months are UTC calendar months.
"""

import asyncio
import os
import time
import uuid
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from typing import Final

from botocore.exceptions import BotoCoreError, ClientError
from webbpulse.billing.core import Plan, UsageView
from webbpulse.billing.metering import BatchSink, DynamoUsageCounter, Meter, UsageAggregator, UsageBatch, usage_period
from webbpulse.dynamodb import Repository
from webbpulse.logging import get_logger
from webbpulse.tenancy.core import OrgId

from app.billing import EVALUATIONS_METER

EVALUATIONS_EVENT_NAME: Final = "flag_evaluations"
"""The Stripe Billing Meter's ``event_name``, matching ``stripe_meters`` in ``terraform/stripe.tf``."""

EVALUATIONS: Final = Meter(name=EVALUATIONS_METER, stripe_event_name=EVALUATIONS_EVENT_NAME, aggregation="sum")
"""The evaluation meter: summed per hour and reported to Stripe hourly."""

METERS: Final = (EVALUATIONS,)
"""Every meter Flagvane counts."""

METER_STATE: Final = "evaluation_meter"
"""The `app.state` attribute holding the `EvaluationMeter`."""

FLUSH_WINDOW_SECONDS: Final = 60
"""How long evaluations wait in process before the next request flushes them."""

_log = get_logger(__name__)


def _utcnow() -> datetime:
    """Return the current UTC time.

    Returns:
        The time, aware.
    """
    return datetime.now(UTC)


def usage_counter(flags: Repository, *, clock: Callable[[], datetime] = _utcnow) -> DynamoUsageCounter:
    """Build the usage counter over the flags table.

    Args:
        flags: The repository over the flags table, which holds the org-scoped counters.
        clock: The current UTC time; tests pass a fixed one.

    Returns:
        The counter, knowing every Flagvane meter.
    """
    return DynamoUsageCounter(flags, METERS, clock=clock)


def _container_source() -> str:
    """Name this process uniquely, so its batch ids never collide with another container's.

    Returns:
        The Lambda log stream name when running on Lambda, else a random id, with the process id.
    """
    stream = os.environ.get("AWS_LAMBDA_LOG_STREAM_NAME") or uuid.uuid4().hex
    return f"{stream}:{os.getpid()}"


class EvaluationMeter:
    """Counts evaluations in process and flushes them to the usage counter without blocking a request.

    One instance serves the whole process. Flushes are serialised by a lock, and a flush that
    finds another in flight does nothing, since the one running writes everything pending.
    """

    def __init__(
        self,
        counter: BatchSink,
        *,
        source: str | None = None,
        max_window_seconds: int = FLUSH_WINDOW_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """Hold the counter; the in-process aggregator is built on the first evaluation.

        Args:
            counter: The usage counter evaluations are flushed to.
            source: What batch ids start with; unique per process by default.
            max_window_seconds: How long evaluations wait in process before a flush is due.
            clock: A monotonic clock in seconds; tests pass their own.
        """
        self._counter = counter
        self._source = source
        self._max_window_seconds = max_window_seconds
        self._clock = clock
        self._aggregator: UsageAggregator | None = None
        self._lock = asyncio.Lock()

    def _get(self) -> UsageAggregator:
        """Return the aggregator, building it the first time.

        Returns:
            The aggregator.
        """
        if self._aggregator is None:
            source = self._source or _container_source()
            self._aggregator = UsageAggregator(self._counter, source, self._max_window_seconds, self._clock)
        return self._aggregator

    def record(self, org_id: OrgId, count: int = 1) -> None:
        """Count evaluations for an org in process.

        Args:
            org_id: The org the evaluations belong to.
            count: How many evaluations were served.
        """
        self._get().add(org_id, EVALUATIONS_METER, count)

    async def flush(self) -> Sequence[UsageBatch]:
        """Write everything counted so far, unless another flush is already writing it.

        A failure is logged and its batches kept for the next flush, so an evaluation's
        response never depends on DynamoDB.

        Returns:
            The batches written, empty when nothing was pending, another flush was running,
            or the write failed.
        """
        if self._aggregator is None or self._lock.locked():
            return ()
        async with self._lock:
            try:
                return await self._aggregator.flush()
            except (BotoCoreError, ClientError):
                _log.exception("Could not flush evaluation counts; they are kept for the next flush.")
                return ()

    async def flush_if_due(self) -> Sequence[UsageBatch]:
        """Flush when evaluations have waited the window or a failed flush left batches.

        Returns:
            The batches written, empty when no flush was due.
        """
        if self._aggregator is None or not self._aggregator.due:
            return ()
        return await self.flush()


def _next_month(moment: datetime) -> datetime:
    """Return the start of the UTC month after the one ``moment`` falls in.

    Args:
        moment: An aware time.

    Returns:
        Midnight UTC on the first of the next month.
    """
    month_start = moment.astimezone(UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return (month_start + timedelta(days=32)).replace(day=1)


class MonthlyUsage:
    """Reads an org's evaluations this UTC month as the billing summary's usage lines."""

    def __init__(self, counter: DynamoUsageCounter, *, clock: Callable[[], datetime] = _utcnow) -> None:
        """Hold the counter the month's total is read from.

        Args:
            counter: The usage counter.
            clock: The current UTC time; tests pass a fixed one.
        """
        self._counter = counter
        self._clock = clock

    async def __call__(self, org_id: OrgId, plan: Plan | None) -> tuple[UsageView, ...]:
        """Return the org's evaluations this month against its plan's allowance.

        Args:
            org_id: The org.
            plan: The plan the org is entitled to, whose evaluation limit is the allowance.

        Returns:
            One usage line for the evaluation meter.
        """
        now = self._clock()
        used = await self._counter.total(org_id, EVALUATIONS_METER, usage_period(now))
        limits = plan.limits if plan is not None else ()
        included = next((limit.included for limit in limits if limit.meter == EVALUATIONS_METER), None)
        return (UsageView(meter=EVALUATIONS_METER, used=used, included=included, period_end=_next_month(now)),)
