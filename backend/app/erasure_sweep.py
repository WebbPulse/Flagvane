"""Finish erasing deleted orgs whose purge failed: a daily sweep over a pending-erasure list.

`webbpulse.tenancy.lifecycle.delete_org` logs a failed purge rather than raising it, and once
the org is ``deleted`` its route answers 404, so nothing would retry the purge. The deletion
route therefore puts the org on a pending-erasure list in the flags table before it deletes
anything, and an EventBridge schedule invokes ``handler`` on the ``org-erasure`` worker Lambda
once a day to settle every org on the list:

- An org that is ``deleted`` is erased again with `OrgEraser.erase`, which is idempotent, and
  the sweep waits for its CDN invalidation. Only once every step succeeded and the
  invalidation reached every edge does the org leave the list.
- An org still ``deleting`` has not had its KEK shredded and is not erased: the purge has only
  ever run after the shred. It stays on the list and is logged until its deletion finishes.
- An org that is absent or live leaves the list without being erased, once its entry is old
  enough that a deletion in flight would already have marked it ``deleting``.

The list is one partition, ``ERASURE#PENDING``, keyed by org id, so a run with nothing pending
costs one empty query. No org's own items start with that key, so the eraser never deletes an
entry. The first run also backfills the list from the directory with every org already
``deleted``, once, so an org deleted before the list existed is covered too.
"""

import asyncio
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Final, Literal, TypedDict

from boto3.dynamodb.conditions import Attr, Key
from webbpulse.dynamodb import Repository
from webbpulse.logging import get_logger
from webbpulse.tenancy.core import OrgId, parse_org_id
from webbpulse.tenancy.store import DynamoOrgDirectory, OrgDirectory

from app.config import get_settings
from app.erasure import ErasureIncompleteError, InvalidationTimeoutError, OrgEraser
from app.tables import physical_repository

PENDING_PARTITION: Final = "ERASURE#PENDING"
"""The flags table partition listing every org whose erasure is not yet confirmed."""

BACKFILL_PARTITION: Final = "ERASURE#BACKFILL"
"""The flags table partition of the item recording that the one-time backfill ran."""

BACKFILL_SORT: Final = "DONE"
"""The sort key of the backfill record."""

SWEEP_BATCH: Final = 25
"""The most pending orgs one run erases; the rest wait for the next run, oldest first."""

SWEEP_BUDGET_SECONDS: Final = 600.0
"""How long one run spends in all waiting for invalidations, inside the worker's timeout."""

STALE_AFTER: Final = timedelta(hours=1)
"""How old an entry for a live or absent org must be before the sweep drops it."""

_PK: Final = "pk"
_SK: Final = "sk"
_ORG_SORT: Final = "ORG"
_DELETED: Final = "deleted"
_DELETING: Final = "deleting"

SweepOutcome = Literal["erased", "incomplete", "awaiting_shred", "dropped"]
"""What one run did with one pending org."""

logger = get_logger(__name__)


class _PendingItem(TypedDict):
    """One pending-erasure entry as the flags table stores it."""

    pk: str
    sk: str
    org_id: str
    marked_at: str


@dataclass(frozen=True, slots=True)
class PendingErasure:
    """One org waiting for its erasure to be confirmed.

    Attributes:
        org_id: The org.
        marked_at: When the org was put on the list.
    """

    org_id: OrgId
    marked_at: datetime


class PendingErasures:
    """The pending-erasure list in the flags table."""

    def __init__(self, flags: Repository, *, now: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
        """Bind the list to the flags table.

        Args:
            flags: The repository over the flags table.
            now: The wall clock entries are stamped with.
        """
        self._flags = flags
        self._now = now

    def mark(self, org_id: OrgId) -> None:
        """Put an org on the list, or restamp it when it is already there.

        Args:
            org_id: The org.

        Raises:
            InvalidOrgId: When ``org_id`` is not a canonical ULID.
        """
        org_id = parse_org_id(org_id)
        item = _PendingItem(pk=PENDING_PARTITION, sk=org_id, org_id=org_id, marked_at=self._now().isoformat())
        self._flags.put(dict(item))

    def clear(self, org_id: OrgId) -> None:
        """Take an org off the list. Clearing an org that is not listed is not an error.

        Args:
            org_id: The org.
        """
        self._flags.delete({_PK: PENDING_PARTITION, _SK: parse_org_id(org_id)})

    def oldest(self, limit: int) -> tuple[PendingErasure, ...]:
        """The longest-listed orgs, by org id, which orders them by creation.

        Args:
            limit: The most entries to answer.

        Returns:
            Up to ``limit`` entries.
        """
        items = self._flags.iter_all(
            self._flags.query_pages(Key(_PK).eq(PENDING_PARTITION), consistent=True),
            reason="cleanup-sweep",
            max_items=limit,
        )
        return tuple(
            PendingErasure(
                org_id=parse_org_id(str(item["org_id"])), marked_at=datetime.fromisoformat(item["marked_at"])
            )
            for item in items
        )

    def backfilled(self) -> bool:
        """Whether the one-time backfill from the directory has run.

        Returns:
            True once `record_backfill` has been called.
        """
        return self._flags.get({_PK: BACKFILL_PARTITION, _SK: BACKFILL_SORT}, consistent=True) is not None

    def record_backfill(self) -> None:
        """Record that the one-time backfill from the directory has run."""
        self._flags.put({_PK: BACKFILL_PARTITION, _SK: BACKFILL_SORT, "backfilled_at": self._now().isoformat()})


@dataclass(frozen=True, slots=True)
class SweepReport:
    """What one run of the sweep did.

    Attributes:
        backfilled: Orgs the one-time backfill put on the list in this run.
        outcomes: What happened to each pending org the run looked at, by org id.
    """

    backfilled: int
    outcomes: Mapping[OrgId, SweepOutcome]

    def summary(self) -> dict[str, int]:
        """Count the run's outcomes, for its log line and its Lambda answer.

        Returns:
            The backfill count and the number of orgs with each outcome.
        """
        counts = dict.fromkeys(("erased", "incomplete", "awaiting_shred", "dropped"), 0)
        for outcome in self.outcomes.values():
            counts[outcome] += 1
        return {"backfilled": self.backfilled, **counts}


class ErasureSweeper:
    """Settles every org on the pending-erasure list."""

    def __init__(  # noqa: PLR0913
        self,
        *,
        pending: PendingErasures,
        directory: OrgDirectory,
        eraser: OrgEraser,
        directory_table: Repository,
        batch: int = SWEEP_BATCH,
        budget_seconds: float = SWEEP_BUDGET_SECONDS,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """Bind the sweep to the list, the directory and the eraser.

        Args:
            pending: The pending-erasure list.
            directory: The org directory, read for each pending org's status.
            eraser: The eraser that hard-deletes an org's data.
            directory_table: The repository over the directory table, scanned once to backfill.
            batch: The most pending orgs one run erases.
            budget_seconds: How long one run spends in all waiting for invalidations.
            now: The wall clock entries are aged by.
            clock: The monotonic clock the budget is measured on.
        """
        self._pending = pending
        self._directory = directory
        self._eraser = eraser
        self._directory_table = directory_table
        self._batch = batch
        self._budget_seconds = budget_seconds
        self._now = now
        self._clock = clock

    def backfill(self) -> int:
        """Put every org the directory holds as ``deleted`` on the list, the first time only.

        Returns:
            How many orgs were listed; 0 once the backfill has run.
        """
        if self._pending.backfilled():
            return 0
        items = self._directory_table.iter_all(
            self._directory_table.scan_pages(
                filter_expression=Attr(_SK).eq(_ORG_SORT) & Attr("status").eq(_DELETED),
                projection="org_id",
                consistent=True,
            ),
            reason="cleanup-sweep",
        )
        org_ids = [parse_org_id(str(item["org_id"])) for item in items]
        for org_id in org_ids:
            self._pending.mark(org_id)
        self._pending.record_backfill()
        logger.info("Backfilled the pending-erasure list from the directory.", extra={"orgs": len(org_ids)})
        return len(org_ids)

    async def sweep(self) -> SweepReport:
        """Run the backfill if it is due, then settle the oldest pending orgs.

        Every pending org is erased first, so their invalidations progress at CloudFront
        together, and then each is waited for out of one shared budget. An org whose
        invalidation is still in progress when the budget runs out stays on the list; the next
        run's erasure answers the same invalidation back and waits again.

        Returns:
            What the run did.
        """
        backfilled = await asyncio.to_thread(self.backfill)
        entries = await asyncio.to_thread(self._pending.oldest, self._batch)
        outcomes: dict[OrgId, SweepOutcome] = {}
        invalidations: dict[OrgId, str] = {}
        for entry in entries:
            outcome, invalidation_id = await self._erase(entry)
            if invalidation_id is None:
                outcomes[entry.org_id] = outcome
            else:
                invalidations[entry.org_id] = invalidation_id
        deadline = self._clock() + self._budget_seconds
        for org_id, invalidation_id in invalidations.items():
            outcomes[org_id] = await self._await_invalidation(org_id, invalidation_id, deadline)
        report = SweepReport(backfilled=backfilled, outcomes=outcomes)
        logger.info("Swept the pending-erasure list.", extra=report.summary())
        return report

    async def _erase(self, entry: PendingErasure) -> tuple[SweepOutcome, str | None]:
        """Erase one pending org if it is deleted, or decide what else to do with its entry.

        Args:
            entry: The pending org.

        Returns:
            The outcome, and the invalidation still to wait for, if any. An ``erased`` outcome
            with no invalidation has already left the list.
        """
        org_id = entry.org_id
        where = {"org_id": org_id}
        org = await self._directory.get_org(org_id)
        status = None if org is None else org.status
        if status == _DELETING:
            logger.warning("A pending org's KEK is not shredded yet; its erasure waits.", extra=where)
            return "awaiting_shred", None
        if status != _DELETED:
            if self._now() - entry.marked_at < STALE_AFTER:
                return "incomplete", None
            await asyncio.to_thread(self._pending.clear, org_id)
            logger.warning(
                "Dropped a pending erasure for an org that is not deleted.", extra={**where, "status": status}
            )
            return "dropped", None
        try:
            erased = await self._eraser.erase(org_id)
        except ErasureIncompleteError as exc:
            logger.warning("A pending org's erasure is still incomplete.", extra={**where, "failed": list(exc.failed)})
            return "incomplete", None
        if erased.invalidation_id is not None:
            return "erased", erased.invalidation_id
        await asyncio.to_thread(self._pending.clear, org_id)
        return "erased", None

    async def _await_invalidation(self, org_id: OrgId, invalidation_id: str, deadline: float) -> SweepOutcome:
        """Wait for an erased org's invalidation within what is left of the budget.

        Args:
            org_id: The org.
            invalidation_id: Its erasure invalidation.
            deadline: When the run's budget runs out, on the monotonic clock.

        Returns:
            ``erased`` once the invalidation completed and the org left the list, else ``incomplete``.
        """
        remaining = max(0.0, deadline - self._clock())
        try:
            await self._eraser.wait_for_invalidation(invalidation_id, timeout_seconds=remaining)
        except InvalidationTimeoutError:
            logger.warning(
                "A pending org's CDN invalidation is still in progress; the next run waits again.",
                extra={"org_id": org_id, "invalidation_id": invalidation_id},
            )
            return "incomplete"
        await asyncio.to_thread(self._pending.clear, org_id)
        return "erased"


def deployed_sweeper() -> ErasureSweeper:
    """Build the sweep the worker's environment describes.

    Returns:
        A sweep over the configured tables, bucket and distribution.
    """
    settings = get_settings()
    flags = physical_repository(settings.flags_table)
    directory_table = physical_repository(settings.directory_table)
    return ErasureSweeper(
        pending=PendingErasures(flags),
        directory=DynamoOrgDirectory(directory_table, flags),
        eraser=OrgEraser.from_settings(settings),
        directory_table=directory_table,
    )


def handler(event: Mapping[str, object], context: object) -> dict[str, int]:
    """The worker Lambda's entry point.

    Args:
        event: The EventBridge schedule event, unused.
        context: The Lambda context, unused.

    Returns:
        The run's outcome counts.
    """
    del event, context
    return asyncio.run(deployed_sweeper().sweep()).summary()
