"""Erase a deleted org's Flagvane data: the hard delete that follows the crypto-shred of its KEK.

`webbpulse.tenancy.lifecycle.delete_org` closes the org, shreds its KEK and marks it deleted,
then hands the org to a product's purge. `OrgEraser.purge` is Flagvane's. Each step removes
one place the org's data sits, and every step is idempotent, so running the eraser again after
a partial failure finishes the job rather than repeating it:

1. The flags table: every item whose partition key leads with ``<org_id>#``, which is every
   project, environment, flag, flag configuration and membership of the org.
2. The SDK keys table: every key issued in the org, found through the table's tenant index.
3. The snapshot bucket: every object version and delete marker under ``snapshots/v1/<org_id>/``.
4. The snapshot CDN: one invalidation of ``/snapshots/v1/<org_id>/*``, sent only once the
   bucket prefix is empty, so an edge cannot refill from it. Its caller reference is derived
   from the org, so a retry gets the invalidation already made back instead of a second one.

A step with nothing configured, such as the bucket before it exists, is skipped with a log
line. A failed step does not stop the independent ones after it; once they have run, the
eraser raises `ErasureIncompleteError` naming every step that failed.

The org directory's own items, the org record, its slug claim and the user mirrors, belong to
the shared directory, which keeps a deleted org as a tombstone so its slug is never reused.
"""

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Final, Literal, Protocol, TypedDict

import boto3
from boto3.dynamodb.conditions import Attr, Key
from webbpulse.dynamodb import Repository
from webbpulse.identity.api_keys import API_KEY_TENANT_INDEX
from webbpulse.logging import get_logger
from webbpulse.tenancy.core import OrgId, org_key_prefix, parse_org_id

from app.config import Settings
from app.publisher import SNAPSHOT_PREFIX
from app.tables import physical_repository

ErasureStep = Literal["flag_items", "sdk_keys", "snapshots", "cdn"]
"""One place the eraser removes an org's data from."""

S3_DELETE_BATCH: Final = 1000
"""The most keys one S3 ``DeleteObjects`` call takes, and so the size of each listing page."""

INVALIDATION_COMPLETED: Final = "Completed"
"""The status CloudFront reports for an invalidation that has reached every edge."""

INVALIDATION_POLL_SECONDS: Final = 10.0
"""How long `OrgEraser.wait_for_invalidation` waits between status reads."""

INVALIDATION_TIMEOUT_SECONDS: Final = 900.0
"""How long `OrgEraser.wait_for_invalidation` waits in all before giving up."""

_FLAGS_PARTITION: Final = "pk"
_FLAGS_SORT: Final = "sk"
_SDK_KEY_HASH: Final = "key_hash"
_SDK_KEY_TENANT: Final = "tenant_id"

logger = get_logger(__name__)


class ErasureIncompleteError(Exception):
    """One or more erasure steps failed; running the eraser again retries them.

    Attributes:
        org_id: The org being erased.
        failed: The steps that raised, in the order they ran.
    """

    def __init__(self, org_id: OrgId, failed: Sequence[ErasureStep]) -> None:
        """Name the org and the steps that failed.

        Args:
            org_id: The org being erased.
            failed: The steps that raised.
        """
        self.org_id = org_id
        self.failed: tuple[ErasureStep, ...] = tuple(failed)
        super().__init__(f"Erasing org {org_id} failed at: {', '.join(self.failed)}.")


class InvalidationTimeoutError(Exception):
    """The CDN invalidation did not complete within the wait allowed."""


class _ObjectVersion(TypedDict):
    """One object version or delete marker, as ``ListObjectVersions`` names it."""

    Key: str
    VersionId: str


class _VersionListing(TypedDict, total=False):
    """The parts of a ``ListObjectVersions`` response the eraser reads."""

    Versions: list[_ObjectVersion]
    DeleteMarkers: list[_ObjectVersion]


class _DeleteBatch(TypedDict):
    """The ``Delete`` argument of ``DeleteObjects``."""

    Objects: list[_ObjectVersion]
    Quiet: bool


class _DeleteError(TypedDict, total=False):
    """One key ``DeleteObjects`` failed to delete."""

    Key: str
    VersionId: str
    Code: str


class _DeleteOutcome(TypedDict, total=False):
    """The parts of a ``DeleteObjects`` response the eraser reads."""

    Errors: list[_DeleteError]


class SnapshotBucketClient(Protocol):
    """The S3 calls the eraser makes, as a boto3 S3 client offers them."""

    def list_object_versions(self, *, Bucket: str, Prefix: str, MaxKeys: int) -> _VersionListing:  # noqa: N803
        """List object versions and delete markers under a prefix.

        Args:
            Bucket: The bucket.
            Prefix: The key prefix.
            MaxKeys: The most entries to answer.

        Returns:
            The listing.
        """
        ...

    def delete_objects(self, *, Bucket: str, Delete: _DeleteBatch) -> _DeleteOutcome:  # noqa: N803
        """Delete object versions and delete markers.

        Args:
            Bucket: The bucket.
            Delete: The versions to delete.

        Returns:
            The outcome, naming any key that was not deleted.
        """
        ...


class _InvalidationPaths(TypedDict):
    """The ``Paths`` of an invalidation batch."""

    Quantity: int
    Items: list[str]


class _InvalidationBatch(TypedDict):
    """The ``InvalidationBatch`` argument of ``CreateInvalidation``."""

    Paths: _InvalidationPaths
    CallerReference: str


class _Invalidation(TypedDict):
    """The parts of an invalidation the eraser reads."""

    Id: str
    Status: str


class _InvalidationResponse(TypedDict):
    """A ``CreateInvalidation`` or ``GetInvalidation`` response."""

    Invalidation: _Invalidation


class SnapshotCdnClient(Protocol):
    """The CloudFront calls the eraser makes, as a boto3 CloudFront client offers them."""

    def create_invalidation(
        self,
        *,
        DistributionId: str,  # noqa: N803
        InvalidationBatch: _InvalidationBatch,  # noqa: N803
    ) -> _InvalidationResponse:
        """Create an invalidation, or answer the one already made with the same caller reference.

        Args:
            DistributionId: The distribution.
            InvalidationBatch: The paths and the caller reference.

        Returns:
            The invalidation.
        """
        ...

    def get_invalidation(self, *, DistributionId: str, Id: str) -> _InvalidationResponse:  # noqa: N803
        """Read an invalidation's status.

        Args:
            DistributionId: The distribution.
            Id: The invalidation.

        Returns:
            The invalidation.
        """
        ...


class Boto3SnapshotBucket:
    """`SnapshotBucketClient` over a boto3 S3 client, holding its bound calls."""

    def __init__(self) -> None:
        """Build the boto3 S3 client and bind the calls the eraser makes."""
        client = boto3.client("s3")
        self.list_object_versions = client.list_object_versions
        self.delete_objects = client.delete_objects


class Boto3SnapshotCdn:
    """`SnapshotCdnClient` over a boto3 CloudFront client, holding its bound calls."""

    def __init__(self) -> None:
        """Build the boto3 CloudFront client and bind the calls the eraser makes."""
        client = boto3.client("cloudfront")
        self.create_invalidation = client.create_invalidation
        self.get_invalidation = client.get_invalidation


@dataclass(frozen=True, slots=True)
class ErasureReport:
    """What one run of the eraser removed.

    Attributes:
        org_id: The org.
        flag_items: Flags table items deleted.
        sdk_keys: SDK key records deleted.
        snapshot_versions: Snapshot object versions and delete markers deleted.
        invalidation_id: The CDN invalidation of the org's snapshot paths, or ``None`` when no
            distribution is configured.
    """

    org_id: OrgId
    flag_items: int
    sdk_keys: int
    snapshot_versions: int
    invalidation_id: str | None


def org_snapshot_prefix(org_id: OrgId) -> str:
    """The S3 key prefix every one of an org's snapshot objects lives under.

    Args:
        org_id: The org.

    Returns:
        ``snapshots/v1/<org_id>/``.

    Raises:
        InvalidOrgId: When ``org_id`` is not a canonical ULID.
    """
    return f"{SNAPSHOT_PREFIX}/{parse_org_id(org_id)}/"


def org_snapshot_path(org_id: OrgId) -> str:
    """The CDN path pattern covering every one of an org's snapshots.

    Args:
        org_id: The org.

    Returns:
        ``/snapshots/v1/<org_id>/*``.

    Raises:
        InvalidOrgId: When ``org_id`` is not a canonical ULID.
    """
    return f"/{org_snapshot_prefix(org_id)}*"


def invalidation_reference(org_id: OrgId) -> str:
    """The caller reference of an org's erasure invalidation, the same on every retry.

    Args:
        org_id: The org.

    Returns:
        ``org-erasure-<org_id>``.

    Raises:
        InvalidOrgId: When ``org_id`` is not a canonical ULID.
    """
    return f"org-erasure-{parse_org_id(org_id)}"


class OrgEraser:
    """Deletes every copy of one org's Flagvane data outside the org directory."""

    def __init__(  # noqa: PLR0913
        self,
        *,
        flags: Repository,
        sdk_keys: Repository,
        snapshot_bucket: str | None = None,
        snapshot_distribution_id: str | None = None,
        s3: SnapshotBucketClient | None = None,
        cloudfront: SnapshotCdnClient | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        """Bind the eraser to the tables, the bucket and the distribution that hold org data.

        Args:
            flags: The repository over the flags table.
            sdk_keys: The repository over the SDK keys table.
            snapshot_bucket: The snapshot bucket, or ``None`` to skip the snapshot step.
            snapshot_distribution_id: The snapshot CloudFront distribution, or ``None`` to skip
                the CDN step.
            s3: The S3 client, defaulting to boto3's when a bucket is configured.
            cloudfront: The CloudFront client, defaulting to boto3's when a distribution is
                configured.
            sleep: Waits between invalidation status reads.
        """
        self._flags = flags
        self._sdk_keys = sdk_keys
        self.snapshot_bucket = snapshot_bucket
        self.snapshot_distribution_id = snapshot_distribution_id
        self._s3 = s3
        self._cloudfront = cloudfront
        self._sleep = sleep

    @classmethod
    def from_settings(cls, settings: Settings) -> "OrgEraser":
        """Build the eraser the settings describe.

        Args:
            settings: The service settings.

        Returns:
            An eraser over the configured tables, bucket and distribution.
        """
        return cls(
            flags=physical_repository(settings.flags_table),
            sdk_keys=physical_repository(settings.sdk_keys_table),
            snapshot_bucket=settings.snapshot_bucket,
            snapshot_distribution_id=settings.snapshot_distribution_id,
        )

    def _bucket_client(self) -> SnapshotBucketClient:
        """The S3 client, built on first use.

        Returns:
            The client.
        """
        if self._s3 is None:
            self._s3 = Boto3SnapshotBucket()
        return self._s3

    def _cdn_client(self) -> SnapshotCdnClient:
        """The CloudFront client, built on first use.

        Returns:
            The client.
        """
        if self._cloudfront is None:
            self._cloudfront = Boto3SnapshotCdn()
        return self._cloudfront

    async def purge(self, org_id: OrgId) -> None:
        """Erase the org, in the shape `webbpulse.tenancy.lifecycle.delete_org` calls a purge.

        Args:
            org_id: The org, already shredded.

        Raises:
            ErasureIncompleteError: When any step failed.
        """
        await self.erase(org_id)

    async def erase(self, org_id: OrgId) -> ErasureReport:
        """Run every erasure step for the org, then report what went.

        Args:
            org_id: The org.

        Returns:
            What this run deleted.

        Raises:
            InvalidOrgId: When ``org_id`` is not a canonical ULID.
            ErasureIncompleteError: When any step failed; the steps that did not depend on it ran.
        """
        org_id = parse_org_id(org_id)
        failed: list[ErasureStep] = []
        where = {"org_id": org_id}
        flag_items = sdk_keys = snapshot_versions = 0
        invalidation_id: str | None = None
        try:
            flag_items = await asyncio.to_thread(self.erase_flag_items, org_id)
        except Exception:
            logger.exception("Erasing the org's flags table items failed.", extra=where)
            failed.append("flag_items")
        try:
            sdk_keys = await asyncio.to_thread(self.erase_sdk_keys, org_id)
        except Exception:
            logger.exception("Erasing the org's SDK keys failed.", extra=where)
            failed.append("sdk_keys")
        try:
            snapshot_versions = await asyncio.to_thread(self.erase_snapshots, org_id)
        except Exception:
            logger.exception("Erasing the org's config snapshots failed; the CDN step waits for a retry.", extra=where)
            failed.extend(("snapshots", "cdn"))
        else:
            try:
                invalidation_id = await asyncio.to_thread(self.invalidate_snapshots, org_id)
            except Exception:
                logger.exception("Invalidating the org's snapshot paths failed.", extra=where)
                failed.append("cdn")
        if failed:
            raise ErasureIncompleteError(org_id, failed)
        report = ErasureReport(
            org_id=org_id,
            flag_items=flag_items,
            sdk_keys=sdk_keys,
            snapshot_versions=snapshot_versions,
            invalidation_id=invalidation_id,
        )
        logger.info(
            "Erased a deleted org's data.",
            extra={
                **where,
                "flag_items": flag_items,
                "sdk_keys": sdk_keys,
                "snapshot_versions": snapshot_versions,
                "invalidation_id": invalidation_id,
            },
        )
        return report

    def erase_flag_items(self, org_id: OrgId) -> int:
        """Delete every flags table item in the org's partitions.

        Args:
            org_id: The org.

        Returns:
            How many items were deleted.
        """
        items = self._flags.iter_all(
            self._flags.scan_pages(
                filter_expression=Attr(_FLAGS_PARTITION).begins_with(org_key_prefix(org_id)),
                projection=f"{_FLAGS_PARTITION}, {_FLAGS_SORT}",
                consistent=True,
            ),
            reason="cleanup-sweep",
        )
        keys = [{_FLAGS_PARTITION: item[_FLAGS_PARTITION], _FLAGS_SORT: item[_FLAGS_SORT]} for item in items]
        return self._flags.delete_many(keys)

    def erase_sdk_keys(self, org_id: OrgId) -> int:
        """Delete every SDK key record issued in the org, revoked ones included.

        Args:
            org_id: The org.

        Returns:
            How many records were deleted.
        """
        items = self._sdk_keys.iter_all(
            self._sdk_keys.query_pages(
                Key(_SDK_KEY_TENANT).eq(org_id), index_name=API_KEY_TENANT_INDEX, projection=_SDK_KEY_HASH
            ),
            reason="cleanup-sweep",
        )
        keys = [{_SDK_KEY_HASH: item[_SDK_KEY_HASH]} for item in items]
        return self._sdk_keys.delete_many(keys)

    def erase_snapshots(self, org_id: OrgId) -> int:
        """Delete every version and delete marker under the org's snapshot prefix.

        Lists and deletes a page at a time until a listing comes back empty, so a run that
        stopped part way through picks up where it left off.

        Args:
            org_id: The org.

        Returns:
            How many versions and delete markers were deleted.

        Raises:
            RuntimeError: When S3 reports a version it did not delete.
        """
        if self.snapshot_bucket is None:
            logger.info("No snapshot bucket is configured; skipping the snapshot erasure.", extra={"org_id": org_id})
            return 0
        client = self._bucket_client()
        prefix = org_snapshot_prefix(org_id)
        deleted = 0
        while True:
            listing = client.list_object_versions(Bucket=self.snapshot_bucket, Prefix=prefix, MaxKeys=S3_DELETE_BATCH)
            page = [*listing.get("Versions", []), *listing.get("DeleteMarkers", [])]
            if not page:
                return deleted
            objects = [_ObjectVersion(Key=entry["Key"], VersionId=entry["VersionId"]) for entry in page]
            batch = _DeleteBatch(Objects=objects, Quiet=True)
            outcome = client.delete_objects(Bucket=self.snapshot_bucket, Delete=batch)
            errors = outcome.get("Errors", [])
            if errors:
                msg = f"S3 did not delete {len(errors)} snapshot versions, first code {errors[0].get('Code')}."
                raise RuntimeError(msg)
            deleted += len(objects)

    def invalidate_snapshots(self, org_id: OrgId) -> str | None:
        """Invalidate every cached copy of the org's snapshots at the CDN.

        Args:
            org_id: The org.

        Returns:
            The invalidation's id, or ``None`` when no distribution is configured.
        """
        where = {"org_id": org_id}
        if self.snapshot_distribution_id is None:
            logger.info("No snapshot distribution is configured; skipping the CDN invalidation.", extra=where)
            return None
        response = self._cdn_client().create_invalidation(
            DistributionId=self.snapshot_distribution_id,
            InvalidationBatch=_InvalidationBatch(
                Paths=_InvalidationPaths(Quantity=1, Items=[org_snapshot_path(org_id)]),
                CallerReference=invalidation_reference(org_id),
            ),
        )
        return response["Invalidation"]["Id"]

    async def wait_for_invalidation(
        self,
        invalidation_id: str,
        *,
        poll_seconds: float = INVALIDATION_POLL_SECONDS,
        timeout_seconds: float = INVALIDATION_TIMEOUT_SECONDS,
    ) -> None:
        """Wait until an invalidation has reached every edge.

        Args:
            invalidation_id: The invalidation, as `invalidate_snapshots` returned it.
            poll_seconds: How long to wait between status reads.
            timeout_seconds: How long to wait in all.

        Raises:
            ValueError: When no distribution is configured.
            InvalidationTimeoutError: When the invalidation is still in progress after ``timeout_seconds``.
        """
        if self.snapshot_distribution_id is None:
            msg = "No snapshot distribution is configured, so there is no invalidation to wait for."
            raise ValueError(msg)
        client = self._cdn_client()
        waited = 0.0
        while True:
            response = await asyncio.to_thread(
                client.get_invalidation, DistributionId=self.snapshot_distribution_id, Id=invalidation_id
            )
            if response["Invalidation"]["Status"] == INVALIDATION_COMPLETED:
                return
            if waited >= timeout_seconds:
                msg = f"Invalidation {invalidation_id} was still in progress after {timeout_seconds:g} seconds."
                raise InvalidationTimeoutError(msg)
            await self._sleep(poll_seconds)
            waited += poll_seconds
