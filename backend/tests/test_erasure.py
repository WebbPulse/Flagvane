"""Tests for erasing a deleted org's flags table items, SDK keys, snapshots and cached snapshots."""

import asyncio
from collections.abc import Callable
from http import HTTPStatus
from typing import Any

import boto3
import pytest
from boto3.dynamodb.conditions import Attr
from fastapi.testclient import TestClient
from webbpulse.tenancy.core import OrgId

from app.erasure import (
    Boto3SnapshotBucket,
    ErasureIncompleteError,
    InvalidationTimeoutError,
    OrgEraser,
    invalidation_reference,
    org_snapshot_path,
    org_snapshot_prefix,
)
from app.publisher import snapshot_prefix
from tests.conftest import OWNER, Tenancy

BUCKET = "flagvane-test-snapshots"
DISTRIBUTION = "EDISTRIBUTION1"

type Json = dict[str, Any]


class FakeCdn:
    """A CloudFront double that answers one invalidation per caller reference, as CloudFront does."""

    def __init__(self, statuses: list[str] | None = None) -> None:
        self.created: list[Json] = []
        self.by_reference: dict[str, str] = {}
        self.statuses = statuses if statuses is not None else ["Completed"]
        self.reads = 0

    def create_invalidation(self, *, DistributionId: str, InvalidationBatch: Any) -> Any:  # noqa: N803
        reference = InvalidationBatch["CallerReference"]
        if reference not in self.by_reference:
            self.by_reference[reference] = f"I{len(self.by_reference) + 1}"
            self.created.append({"distribution": DistributionId, **InvalidationBatch})
        return {"Invalidation": {"Id": self.by_reference[reference], "Status": "InProgress"}}

    def get_invalidation(self, *, DistributionId: str, Id: str) -> Any:  # noqa: N803
        assert DistributionId == DISTRIBUTION
        status = self.statuses[min(self.reads, len(self.statuses) - 1)]
        self.reads += 1
        return {"Invalidation": {"Id": Id, "Status": status}}


class FailingCdn(FakeCdn):
    """A CloudFront double whose invalidations always fail."""

    def create_invalidation(self, *, DistributionId: str, InvalidationBatch: Any) -> Any:  # noqa: N803
        msg = f"throttled invalidating {InvalidationBatch['Paths']['Items']} on {DistributionId}"
        raise RuntimeError(msg)


def _seed(client: TestClient, org: str) -> None:
    """Create a project with an environment, a flag and an SDK key in an org."""
    project = f"/v1/orgs/{org}/projects/web"
    assert client.post(f"/v1/orgs/{org}/projects", json={"key": "web", "name": "Web"}).status_code == HTTPStatus.CREATED
    created = client.post(f"{project}/environments", json={"key": "production", "name": "Production"})
    assert created.status_code == HTTPStatus.CREATED
    flag = {
        "key": "checkout",
        "name": "Checkout",
        "kind": "boolean",
        "variations": [{"value": True}, {"value": False}],
        "defaults": {"on_variation": 0, "off_variation": 1},
    }
    assert client.post(f"{project}/flags", json=flag).status_code == HTTPStatus.CREATED
    minted = client.post(f"{project}/environments/production/sdk-keys", json={"name": "server", "kind": "server"})
    assert minted.status_code == HTTPStatus.CREATED


def _org_items(tenancy: Tenancy, org: str) -> list[Json]:
    """Every flags table item in an org's partitions."""
    flags = tenancy.flags
    return list(
        flags.iter_all(
            flags.scan_pages(filter_expression=Attr("pk").begins_with(f"{org}#"), consistent=True),
            reason="completeness-check",
        )
    )


def _versions(s3: Any, prefix: str) -> list[str]:
    """Every object version and delete marker key under a prefix."""
    listing = s3.list_object_versions(Bucket=BUCKET, Prefix=prefix)
    return [entry["Key"] for entry in [*listing.get("Versions", []), *listing.get("DeleteMarkers", [])]]


@pytest.fixture
def s3(dynamodb_resource: Any) -> Any:
    """A versioned moto snapshot bucket, in the mocked account the tables live in."""
    client = boto3.client("s3", region_name=dynamodb_resource.meta.client.meta.region_name)
    client.create_bucket(Bucket=BUCKET, CreateBucketConfiguration={"LocationConstraint": "us-west-2"})
    client.put_bucket_versioning(Bucket=BUCKET, VersioningConfiguration={"Status": "Enabled"})
    return client


@pytest.fixture
def orgs(tenancy: Tenancy, client_for: Callable[[str], TestClient]) -> tuple[OrgId, OrgId]:
    """Two seeded orgs owned by `OWNER`: the one to erase, then a bystander."""
    owner = client_for(OWNER)
    doomed = tenancy.create_org("doomed")
    bystander = tenancy.create_org("bystander")
    _seed(owner, doomed)
    _seed(owner, bystander)
    return doomed, bystander


def _put_snapshots(s3: Any, org: str) -> None:
    """Write two versions of a snapshot, then delete it, leaving versions and a delete marker."""
    key = f"{snapshot_prefix(org, 'web', 'production', 'server', 'token')}latest.json"
    s3.put_object(Bucket=BUCKET, Key=key, Body=b"{}")
    s3.put_object(Bucket=BUCKET, Key=key, Body=b"{ }")
    s3.delete_object(Bucket=BUCKET, Key=key)


def _eraser(tenancy: Tenancy, s3: Any, cdn: FakeCdn | None = None) -> OrgEraser:
    """An eraser over the test tables, the moto bucket and a CDN double."""
    return OrgEraser(
        flags=tenancy.flags,
        sdk_keys=tenancy.sdk_keys._repo,
        snapshot_bucket=BUCKET,
        snapshot_distribution_id=DISTRIBUTION,
        s3=s3,
        cloudfront=cdn if cdn is not None else FakeCdn(),
    )


def test_the_eraser_removes_every_copy_of_one_org_and_nothing_else(
    tenancy: Tenancy, s3: Any, orgs: tuple[OrgId, OrgId]
) -> None:
    doomed, bystander = orgs
    _put_snapshots(s3, doomed)
    _put_snapshots(s3, bystander)
    bystander_items = _org_items(tenancy, bystander)
    cdn = FakeCdn()

    report = asyncio.run(_eraser(tenancy, s3, cdn).erase(doomed))

    assert _org_items(tenancy, doomed) == []
    assert tenancy.sdk_keys.list_for_tenant(doomed) == []
    assert _versions(s3, org_snapshot_prefix(doomed)) == []
    assert report.flag_items > 0
    assert report.sdk_keys == 1
    assert report.snapshot_versions == 3
    assert report.invalidation_id == "I1"
    assert cdn.created == [
        {
            "distribution": DISTRIBUTION,
            "Paths": {"Quantity": 1, "Items": [f"/snapshots/v1/{doomed}/*"]},
            "CallerReference": f"org-erasure-{doomed}",
        }
    ]
    assert _org_items(tenancy, bystander) == bystander_items
    assert len(tenancy.sdk_keys.list_for_tenant(bystander)) == 1
    assert len(_versions(s3, org_snapshot_prefix(bystander))) == 3


def test_erasing_again_is_a_no_op_that_reuses_the_invalidation(
    tenancy: Tenancy, s3: Any, orgs: tuple[OrgId, OrgId]
) -> None:
    doomed, _ = orgs
    _put_snapshots(s3, doomed)
    cdn = FakeCdn()
    eraser = _eraser(tenancy, s3, cdn)
    asyncio.run(eraser.erase(doomed))

    again = asyncio.run(eraser.erase(doomed))

    assert (again.flag_items, again.sdk_keys, again.snapshot_versions) == (0, 0, 0)
    assert again.invalidation_id == "I1"
    assert len(cdn.created) == 1


def test_the_snapshot_erasure_pages_through_large_prefixes(
    tenancy: Tenancy, s3: Any, orgs: tuple[OrgId, OrgId], monkeypatch: pytest.MonkeyPatch
) -> None:
    doomed, _ = orgs
    monkeypatch.setattr("app.erasure.S3_DELETE_BATCH", 2)
    for index in range(5):
        s3.put_object(Bucket=BUCKET, Key=f"{org_snapshot_prefix(doomed)}web/production/server/{index}.json", Body=b"{}")

    assert _eraser(tenancy, s3).erase_snapshots(doomed) == 5
    assert _versions(s3, org_snapshot_prefix(doomed)) == []


def test_unconfigured_storage_is_skipped(tenancy: Tenancy, orgs: tuple[OrgId, OrgId]) -> None:
    doomed, _ = orgs
    eraser = OrgEraser(flags=tenancy.flags, sdk_keys=tenancy.sdk_keys._repo)

    report = asyncio.run(eraser.erase(doomed))

    assert report.snapshot_versions == 0
    assert report.invalidation_id is None
    assert _org_items(tenancy, doomed) == []


def test_a_failed_step_does_not_stop_the_others_and_is_reported(
    tenancy: Tenancy, s3: Any, orgs: tuple[OrgId, OrgId]
) -> None:
    doomed, _ = orgs
    _put_snapshots(s3, doomed)

    with pytest.raises(ErasureIncompleteError) as raised:
        asyncio.run(_eraser(tenancy, s3, FailingCdn()).erase(doomed))

    assert raised.value.failed == ("cdn",)
    assert _org_items(tenancy, doomed) == []
    assert tenancy.sdk_keys.list_for_tenant(doomed) == []
    assert _versions(s3, org_snapshot_prefix(doomed)) == []


def test_the_cdn_is_not_invalidated_while_snapshots_remain(tenancy: Tenancy, orgs: tuple[OrgId, OrgId]) -> None:
    doomed, _ = orgs
    cdn = FakeCdn()
    eraser = OrgEraser(
        flags=tenancy.flags,
        sdk_keys=tenancy.sdk_keys._repo,
        snapshot_bucket="flagvane-test-missing-bucket",
        snapshot_distribution_id=DISTRIBUTION,
        s3=Boto3SnapshotBucket(),
        cloudfront=cdn,
    )

    with pytest.raises(ErasureIncompleteError) as raised:
        asyncio.run(eraser.erase(doomed))

    assert raised.value.failed == ("snapshots", "cdn")
    assert cdn.created == []
    assert _org_items(tenancy, doomed) == []


def test_waiting_for_an_invalidation_polls_until_it_completes(tenancy: Tenancy) -> None:
    cdn = FakeCdn(statuses=["InProgress", "InProgress", "Completed"])
    slept: list[float] = []

    async def sleep(seconds: float) -> None:
        slept.append(seconds)

    eraser = OrgEraser(
        flags=tenancy.flags,
        sdk_keys=tenancy.sdk_keys._repo,
        snapshot_distribution_id=DISTRIBUTION,
        cloudfront=cdn,
        sleep=sleep,
    )

    asyncio.run(eraser.wait_for_invalidation("I1", poll_seconds=5))

    assert slept == [5, 5]


def test_waiting_for_an_invalidation_gives_up_after_the_timeout(tenancy: Tenancy) -> None:
    async def sleep(_: float) -> None:
        return None

    eraser = OrgEraser(
        flags=tenancy.flags,
        sdk_keys=tenancy.sdk_keys._repo,
        snapshot_distribution_id=DISTRIBUTION,
        cloudfront=FakeCdn(statuses=["InProgress"]),
        sleep=sleep,
    )

    with pytest.raises(InvalidationTimeoutError):
        asyncio.run(eraser.wait_for_invalidation("I1", poll_seconds=10, timeout_seconds=30))


def test_waiting_needs_a_distribution(tenancy: Tenancy) -> None:
    eraser = OrgEraser(flags=tenancy.flags, sdk_keys=tenancy.sdk_keys._repo)

    with pytest.raises(ValueError, match="distribution"):
        asyncio.run(eraser.wait_for_invalidation("I1"))


def test_paths_are_scoped_to_one_canonical_org(orgs: tuple[OrgId, OrgId]) -> None:
    doomed, _ = orgs
    assert org_snapshot_prefix(doomed) == f"snapshots/v1/{doomed}/"
    assert org_snapshot_path(doomed) == f"/snapshots/v1/{doomed}/*"
    assert invalidation_reference(doomed) == f"org-erasure-{doomed}"
    with pytest.raises(ValueError, match=r"."):
        org_snapshot_prefix(OrgId("not-an-org"))
