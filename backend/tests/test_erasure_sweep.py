"""Tests for the daily sweep that finishes erasing deleted orgs whose purge failed."""

import asyncio
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from typing import Any, Final

import boto3
import pytest
from boto3.dynamodb.conditions import Attr, Key
from fastapi.testclient import TestClient
from webbpulse.dynamodb import Repository
from webbpulse.tenancy.core import OrgId

from app import erasure_sweep
from app.erasure import ErasureIncompleteError, OrgEraser
from app.erasure_sweep import PENDING_PARTITION, ErasureSweeper, PendingErasures, SweepReport
from app.publisher import snapshot_prefix
from tests.conftest import DIRECTORY_TABLE, OWNER, Tenancy
from tests.test_erasure import BUCKET, DISTRIBUTION, FailingCdn, FakeCdn

NOW: Final = datetime(2026, 12, 27, 4, 30, tzinfo=UTC)

type Json = dict[str, Any]


class Clock:
    """A monotonic clock the fake sleep advances, and a wall clock a test sets."""

    def __init__(self) -> None:
        self.now = 0.0
        self.wall = NOW

    def __call__(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture
def s3(dynamodb_resource: Any) -> Any:
    """A versioned moto snapshot bucket, in the mocked account the tables live in."""
    client = boto3.client("s3", region_name=dynamodb_resource.meta.client.meta.region_name)
    client.create_bucket(Bucket=BUCKET, CreateBucketConfiguration={"LocationConstraint": "us-west-2"})
    client.put_bucket_versioning(Bucket=BUCKET, VersioningConfiguration={"Status": "Enabled"})
    return client


def _seed(client: TestClient, org: str) -> None:
    """Create a project with an environment and an SDK key in an org."""
    project = f"/v1/orgs/{org}/projects/web"
    assert client.post(f"/v1/orgs/{org}/projects", json={"key": "web", "name": "Web"}).status_code == HTTPStatus.CREATED
    created = client.post(f"{project}/environments", json={"key": "production", "name": "Production"})
    assert created.status_code == HTTPStatus.CREATED
    minted = client.post(f"{project}/environments/production/sdk-keys", json={"name": "server", "kind": "server"})
    assert minted.status_code == HTTPStatus.CREATED


def _put_snapshots(s3: Any, org: str) -> None:
    """Write two versions of a snapshot, then delete it, leaving versions and a delete marker."""
    key = f"{snapshot_prefix(org, 'web', 'production', 'server', 'token')}latest.json"
    s3.put_object(Bucket=BUCKET, Key=key, Body=b"{}")
    s3.put_object(Bucket=BUCKET, Key=key, Body=b"{ }")
    s3.delete_object(Bucket=BUCKET, Key=key)


def _versions(s3: Any, org: str) -> list[str]:
    """Every object version and delete marker key under an org's snapshot prefix."""
    listing = s3.list_object_versions(Bucket=BUCKET, Prefix=f"snapshots/v1/{org}/")
    return [entry["Key"] for entry in [*listing.get("Versions", []), *listing.get("DeleteMarkers", [])]]


def _org_items(tenancy: Tenancy, org: str) -> list[Json]:
    """Every flags table item in an org's partitions."""
    flags = tenancy.flags
    pages = flags.scan_pages(filter_expression=Attr("pk").begins_with(f"{org}#"), consistent=True)
    return list(flags.iter_all(pages, reason="completeness-check"))


def _pending_ids(tenancy: Tenancy) -> list[str]:
    """The org ids on the pending-erasure list."""
    pages = tenancy.flags.query_pages(Key("pk").eq(PENDING_PARTITION), consistent=True)
    return [item["sk"] for item in tenancy.flags.iter_all(pages, reason="completeness-check")]


def _delete(tenancy: Tenancy, org: OrgId, *, finished: bool = True) -> None:
    """Move an org through the lifecycle statuses `delete_org` sets, without erasing anything."""
    asyncio.run(tenancy.directory.set_status(org, "deleting"))
    if finished:
        asyncio.run(tenancy.directory.set_status(org, "deleted"))


def _eraser(tenancy: Tenancy, s3: Any, cdn: FakeCdn, clock: Clock) -> OrgEraser:
    """An eraser over the test tables, the moto bucket and a CDN double, sleeping on the fake clock."""
    return OrgEraser(
        flags=tenancy.flags,
        sdk_keys=tenancy.sdk_keys._repo,
        snapshot_bucket=BUCKET,
        snapshot_distribution_id=DISTRIBUTION,
        s3=s3,
        cloudfront=cdn,
        sleep=clock.sleep,
    )


def _sweeper(
    tenancy: Tenancy,
    eraser: OrgEraser,
    clock: Clock,
    *,
    batch: int = 25,
    budget_seconds: float = 600.0,
) -> ErasureSweeper:
    """A sweep over the test tables on the fake clocks."""
    return ErasureSweeper(
        pending=PendingErasures(tenancy.flags, now=lambda: NOW),
        directory=tenancy.directory,
        eraser=eraser,
        directory_table=Repository(DIRECTORY_TABLE),
        batch=batch,
        budget_seconds=budget_seconds,
        now=lambda: clock.wall,
        clock=clock,
    )


@pytest.fixture
def seeded(tenancy: Tenancy, client_for: Callable[[str], TestClient]) -> tuple[OrgId, OrgId]:
    """Two seeded orgs owned by `OWNER`: the one deleted, then a bystander."""
    owner = client_for(OWNER)
    doomed = tenancy.create_org("doomed")
    bystander = tenancy.create_org("bystander")
    _seed(owner, doomed)
    _seed(owner, bystander)
    return doomed, bystander


def test_an_org_whose_purge_failed_is_erased_by_the_next_run(
    tenancy: Tenancy, s3: Any, seeded: tuple[OrgId, OrgId]
) -> None:
    doomed, bystander = seeded
    _put_snapshots(s3, doomed)
    _put_snapshots(s3, bystander)
    bystander_items = _org_items(tenancy, bystander)
    clock = Clock()
    PendingErasures(tenancy.flags, now=lambda: NOW).mark(doomed)
    _delete(tenancy, doomed)
    with pytest.raises(ErasureIncompleteError):
        asyncio.run(_eraser(tenancy, s3, FailingCdn(), clock).purge(doomed))
    cdn = FakeCdn(statuses=["InProgress", "Completed"])

    report = asyncio.run(_sweeper(tenancy, _eraser(tenancy, s3, cdn, clock), clock).sweep())

    assert report.outcomes == {doomed: "erased"}
    assert _org_items(tenancy, doomed) == []
    assert tenancy.sdk_keys.list_for_tenant(doomed) == []
    assert _versions(s3, doomed) == []
    assert [entry["CallerReference"] for entry in cdn.created] == [f"org-erasure-{doomed}"]
    assert cdn.reads == 2
    assert _pending_ids(tenancy) == []
    assert _org_items(tenancy, bystander) == bystander_items
    assert len(tenancy.sdk_keys.list_for_tenant(bystander)) == 1
    assert len(_versions(s3, bystander)) == 3


def test_a_run_with_nothing_pending_erases_nothing(tenancy: Tenancy, s3: Any, seeded: tuple[OrgId, OrgId]) -> None:
    clock = Clock()
    cdn = FakeCdn()
    sweeper = _sweeper(tenancy, _eraser(tenancy, s3, cdn, clock), clock)
    asyncio.run(sweeper.sweep())

    report = asyncio.run(sweeper.sweep())

    assert report == SweepReport(backfilled=0, outcomes={})
    assert cdn.created == []
    assert all(_org_items(tenancy, org) for org in seeded)


def test_an_erasure_that_fails_again_stays_pending(tenancy: Tenancy, s3: Any, seeded: tuple[OrgId, OrgId]) -> None:
    doomed, _ = seeded
    clock = Clock()
    PendingErasures(tenancy.flags, now=lambda: NOW).mark(doomed)
    _delete(tenancy, doomed)

    report = asyncio.run(_sweeper(tenancy, _eraser(tenancy, s3, FailingCdn(), clock), clock).sweep())

    assert report.outcomes == {doomed: "incomplete"}
    assert _pending_ids(tenancy) == [doomed]


def test_an_invalidation_still_in_progress_keeps_the_org_pending_until_a_later_run(
    tenancy: Tenancy, s3: Any, seeded: tuple[OrgId, OrgId]
) -> None:
    doomed, _ = seeded
    clock = Clock()
    PendingErasures(tenancy.flags, now=lambda: NOW).mark(doomed)
    _delete(tenancy, doomed)
    cdn = FakeCdn(statuses=["InProgress"])
    eraser = _eraser(tenancy, s3, cdn, clock)

    first = asyncio.run(_sweeper(tenancy, eraser, clock, budget_seconds=30).sweep())
    cdn.statuses = ["Completed"]
    second = asyncio.run(_sweeper(tenancy, eraser, clock, budget_seconds=30).sweep())

    assert first.outcomes == {doomed: "incomplete"}
    assert second.outcomes == {doomed: "erased"}
    assert len(cdn.created) == 1
    assert _pending_ids(tenancy) == []


def test_an_org_still_deleting_is_not_erased(tenancy: Tenancy, s3: Any, seeded: tuple[OrgId, OrgId]) -> None:
    doomed, _ = seeded
    clock = Clock()
    PendingErasures(tenancy.flags, now=lambda: NOW).mark(doomed)
    _delete(tenancy, doomed, finished=False)
    clock.wall = NOW + timedelta(days=2)
    cdn = FakeCdn()

    report = asyncio.run(_sweeper(tenancy, _eraser(tenancy, s3, cdn, clock), clock).sweep())

    assert report.outcomes == {doomed: "awaiting_shred"}
    assert _org_items(tenancy, doomed) != []
    assert cdn.created == []
    assert _pending_ids(tenancy) == [doomed]


@pytest.mark.parametrize(("age", "outcome"), [(timedelta(minutes=5), "incomplete"), (timedelta(hours=2), "dropped")])
def test_a_live_org_is_never_erased_and_leaves_the_list_once_its_entry_is_stale(
    tenancy: Tenancy, s3: Any, seeded: tuple[OrgId, OrgId], age: timedelta, outcome: str
) -> None:
    doomed, _ = seeded
    clock = Clock()
    PendingErasures(tenancy.flags, now=lambda: NOW).mark(doomed)
    clock.wall = NOW + age
    cdn = FakeCdn()

    report = asyncio.run(_sweeper(tenancy, _eraser(tenancy, s3, cdn, clock), clock).sweep())

    assert report.outcomes == {doomed: outcome}
    assert _org_items(tenancy, doomed) != []
    assert cdn.created == []
    assert (_pending_ids(tenancy) == [doomed]) is (outcome == "incomplete")


def test_the_first_run_backfills_every_deleted_org_once(tenancy: Tenancy, s3: Any, seeded: tuple[OrgId, OrgId]) -> None:
    doomed, bystander = seeded
    _delete(tenancy, doomed)
    clock = Clock()
    cdn = FakeCdn()
    sweeper = _sweeper(tenancy, _eraser(tenancy, s3, cdn, clock), clock)

    first = asyncio.run(sweeper.sweep())
    second = asyncio.run(sweeper.sweep())

    assert first.backfilled == 1
    assert first.outcomes == {doomed: "erased"}
    assert second == SweepReport(backfilled=0, outcomes={})
    assert _org_items(tenancy, doomed) == []
    assert _org_items(tenancy, bystander) != []


def test_a_run_settles_at_most_one_batch_oldest_first(tenancy: Tenancy, s3: Any) -> None:
    orgs = [tenancy.create_org(f"gone-{index}") for index in range(3)]
    pending = PendingErasures(tenancy.flags, now=lambda: NOW)
    for org in orgs:
        _delete(tenancy, org)
        pending.mark(org)
    clock = Clock()

    report = asyncio.run(_sweeper(tenancy, _eraser(tenancy, s3, FakeCdn(), clock), clock, batch=2).sweep())

    assert list(report.outcomes) == sorted(orgs)[:2]
    assert _pending_ids(tenancy) == sorted(orgs)[2:]


def test_the_pending_list_is_out_of_reach_of_the_eraser(tenancy: Tenancy, s3: Any, seeded: tuple[OrgId, OrgId]) -> None:
    doomed, bystander = seeded
    pending = PendingErasures(tenancy.flags, now=lambda: NOW)
    pending.mark(doomed)
    pending.mark(bystander)
    clock = Clock()

    asyncio.run(_eraser(tenancy, s3, FakeCdn(), clock).erase(doomed))

    assert _pending_ids(tenancy) == sorted([doomed, bystander])


def test_the_handler_sweeps_the_deployed_tables(tenancy: Tenancy, monkeypatch: pytest.MonkeyPatch) -> None:
    org = tenancy.create_org("gone")
    _delete(tenancy, org)
    monkeypatch.delenv("SNAPSHOT_BUCKET", raising=False)
    monkeypatch.delenv("SNAPSHOT_DISTRIBUTION_ID", raising=False)

    summary = erasure_sweep.handler({}, None)

    assert summary == {"backfilled": 1, "erased": 1, "incomplete": 0, "awaiting_shred": 0, "dropped": 0}
    assert _pending_ids(tenancy) == []
