"""Publish environment config snapshots to S3 on every flag change, for CloudFront to serve.

Each environment is published as a server and a client snapshot, each written twice under
``snapshots/v1/<org_id>/<project_key>/<environment_key>/<variant>/<token>/``:

- ``<sha256>.json``: the content-addressed, immutable copy. Writing it again is a no-op,
  so a repeated publish of an unchanged config leaves history untouched. It is tagged as
  history, which the bucket's lifecycle rule expires.
- ``latest.json``: the current snapshot, short-lived in caches, so a change reaches polling
  SDKs within seconds and an unchanged one revalidates to ``304`` at the edge.

``<token>`` is the variant's `SnapshotTokens` entry: an unguessable random value that is the
only authorization a CDN read needs. Nothing lists the bucket, so a path without the current
token answers ``403``. Rotating a token retires the old path's ``latest.json``.

Writes go through the `SnapshotWriter` protocol; `S3SnapshotWriter` is the production writer.
With no bucket configured nothing is written and a log line says so, so the API runs before
the bucket exists. A failed write is logged rather than raised: the flag change itself has
already committed, and the next change republishes the whole environment.
"""

import asyncio
import secrets
from collections.abc import Iterable
from dataclasses import dataclass, replace
from functools import partial
from typing import Final, Protocol

import boto3
from botocore.exceptions import ClientError
from webbpulse.logging import get_logger

from app.config import get_settings
from app.models import Flag, FlagEnvironment
from app.snapshot import SNAPSHOT_VARIANTS, SnapshotVariant, client_hash_salt, encode_snapshot, environment_snapshot

SNAPSHOT_PREFIX: Final = "snapshots/v1"
"""The key prefix every snapshot object is written under."""

LATEST_NAME: Final = "latest.json"
"""The object name of an environment variant's current snapshot."""

CONTENT_TYPE: Final = "application/json"
"""The content type of every snapshot object."""

IMMUTABLE_CACHE_CONTROL: Final = "public, max-age=31536000, immutable"
"""Cache-Control of a content-addressed snapshot: its bytes never change."""

LATEST_CACHE_CONTROL: Final = "public, max-age=10, must-revalidate"
"""Cache-Control of the current snapshot, short enough that a change is seen within 30 seconds."""

HISTORY_TAGGING: Final = "flagvane-snapshot=history"
"""The object tagging of a content-addressed snapshot, which the bucket's lifecycle rule expires."""

TOKEN_BYTES: Final = 32
"""Random bytes in a snapshot token: 256 bits, well past the 128 the read authorization needs."""

_EXISTING_OBJECT_CODES: Final = frozenset({"PreconditionFailed", "ConditionalRequestConflict"})
"""S3 error codes meaning an ``If-None-Match: *`` write found the object already there."""

logger = get_logger(__name__)


def new_snapshot_token() -> str:
    """Draw a fresh snapshot token.

    Returns:
        `TOKEN_BYTES` random bytes, URL-safe base64 encoded without padding.
    """
    return secrets.token_urlsafe(TOKEN_BYTES)


@dataclass(frozen=True, slots=True)
class SnapshotTokens:
    """An environment's snapshot tokens, one per variant, so a client key never learns the server path.

    Attributes:
        server: The token in the server snapshot's path.
        client: The token in the client snapshot's path.
    """

    server: str
    client: str

    @classmethod
    def generate(cls) -> "SnapshotTokens":
        """Draw fresh tokens for both variants.

        Returns:
            The tokens.
        """
        return cls(server=new_snapshot_token(), client=new_snapshot_token())

    def for_variant(self, variant: SnapshotVariant) -> str:
        """The token of one variant.

        Args:
            variant: The snapshot variant.

        Returns:
            Its token.
        """
        return self.server if variant == "server" else self.client

    def rotated(self, variant: SnapshotVariant) -> "SnapshotTokens":
        """A copy with one variant's token replaced by a fresh one.

        Args:
            variant: The variant to rotate.

        Returns:
            The new tokens.
        """
        if variant == "server":
            return replace(self, server=new_snapshot_token())
        return replace(self, client=new_snapshot_token())


@dataclass(frozen=True, slots=True)
class SnapshotObject:
    """One snapshot object to write.

    Attributes:
        key: The S3 object key.
        body: The canonical snapshot JSON.
        digest: The hex SHA-256 of ``body``, stored as object metadata.
        cache_control: The Cache-Control header CloudFront and SDKs see.
        immutable: Whether the key is content-addressed, so an existing object is left alone.
    """

    key: str
    body: bytes
    digest: str
    cache_control: str
    immutable: bool


class SnapshotWriter(Protocol):
    """Where snapshot objects are written; `S3SnapshotWriter` writes them to a bucket."""

    async def put(self, snapshot_object: SnapshotObject) -> None:
        """Write one snapshot object.

        Args:
            snapshot_object: The object.
        """
        ...

    async def delete(self, key: str) -> None:
        """Delete one object; deleting an absent object is not an error.

        Args:
            key: The object key.
        """
        ...


type _S3Argument = str | bytes | dict[str, str]
"""A value the writer passes to ``put_object``: a name, the body, or the metadata."""


class PutObject(Protocol):
    """An S3 ``PutObject`` call, such as a boto3 S3 client's ``put_object``."""

    def __call__(self, **arguments: _S3Argument) -> object:
        """Write an object.

        Args:
            arguments: The ``PutObject`` parameters, in boto3's names.

        Returns:
            The S3 response.
        """
        ...


class DeleteObject(Protocol):
    """An S3 ``DeleteObject`` call, such as a boto3 S3 client's ``delete_object``."""

    def __call__(self, *, Bucket: str, Key: str) -> object:  # noqa: N803
        """Delete an object.

        Args:
            Bucket: The bucket name.
            Key: The object key.

        Returns:
            The S3 response.
        """
        ...


class S3SnapshotWriter:
    """Writes snapshot objects to an S3 bucket."""

    def __init__(
        self, bucket: str, put_object: PutObject | None = None, delete_object: DeleteObject | None = None
    ) -> None:
        """Bind the writer to a bucket.

        Args:
            bucket: The bucket name.
            put_object: The ``PutObject`` call, defaulting to a boto3 S3 client's for the
                ambient region and credentials.
            delete_object: The ``DeleteObject`` call, defaulting to the same client's.
        """
        self.bucket = bucket
        if put_object is None or delete_object is None:
            client = boto3.client("s3")
            put_object = put_object if put_object is not None else client.put_object
            delete_object = delete_object if delete_object is not None else client.delete_object
        self._put_object: PutObject = put_object
        self._delete_object: DeleteObject = delete_object

    async def put(self, snapshot_object: SnapshotObject) -> None:
        """Write one snapshot object; a content-addressed one only when it does not exist yet.

        Args:
            snapshot_object: The object.

        Raises:
            ClientError: When S3 refuses the write for any reason but the object already existing.
        """
        arguments: dict[str, _S3Argument] = {
            "Bucket": self.bucket,
            "Key": snapshot_object.key,
            "Body": snapshot_object.body,
            "ContentType": CONTENT_TYPE,
            "CacheControl": snapshot_object.cache_control,
            "Metadata": {"sha256": snapshot_object.digest},
        }
        if snapshot_object.immutable:
            arguments["IfNoneMatch"] = "*"
            arguments["Tagging"] = HISTORY_TAGGING
        write = partial(self._put_object, **arguments)
        try:
            await asyncio.to_thread(write)
        except ClientError as exc:
            if not snapshot_object.immutable or exc.response.get("Error", {}).get("Code") not in _EXISTING_OBJECT_CODES:
                raise

    async def delete(self, key: str) -> None:
        """Delete one object; S3 treats deleting an absent object as success.

        Args:
            key: The object key.
        """
        await asyncio.to_thread(partial(self._delete_object, Bucket=self.bucket, Key=key))


def snapshot_prefix(org_id: str, project_key: str, environment_key: str, variant: SnapshotVariant, token: str) -> str:
    """The key prefix of one environment variant's snapshot objects under one token.

    Args:
        org_id: The org.
        project_key: The project.
        environment_key: The environment.
        variant: The snapshot variant.
        token: The variant's snapshot token.

    Returns:
        The prefix, ending in a slash.
    """
    return f"{SNAPSHOT_PREFIX}/{org_id}/{project_key}/{environment_key}/{variant}/{token}/"


def latest_key(org_id: str, project_key: str, environment_key: str, variant: SnapshotVariant, token: str) -> str:
    """The key of one environment variant's current snapshot, the object SDKs poll through the CDN.

    Args:
        org_id: The org.
        project_key: The project.
        environment_key: The environment.
        variant: The snapshot variant.
        token: The variant's snapshot token.

    Returns:
        The object key.
    """
    return f"{snapshot_prefix(org_id, project_key, environment_key, variant, token)}{LATEST_NAME}"


def snapshot_objects(
    org_id: str,
    project_key: str,
    environment_key: str,
    flags: Iterable[tuple[Flag, FlagEnvironment]],
    tokens: SnapshotTokens,
) -> list[SnapshotObject]:
    """Render the objects publishing one environment writes, content-addressed copies first.

    Args:
        org_id: The org.
        project_key: The project.
        environment_key: The environment.
        flags: Every flag of the project, archived ones included, with its configuration here.
        tokens: The environment's snapshot tokens, one in each variant's path.

    Returns:
        For each variant, its content-addressed object and then its ``latest.json``.
    """
    flags = list(flags)
    objects: list[SnapshotObject] = []
    for variant in SNAPSHOT_VARIANTS:
        snapshot = environment_snapshot(
            project_key,
            environment_key,
            flags,
            variant,
            hash_salt=client_hash_salt(org_id, project_key, environment_key),
        )
        encoded = encode_snapshot(snapshot)
        prefix = snapshot_prefix(org_id, project_key, environment_key, variant, tokens.for_variant(variant))
        objects.append(
            SnapshotObject(
                key=f"{prefix}{encoded.digest}.json",
                body=encoded.body,
                digest=encoded.digest,
                cache_control=IMMUTABLE_CACHE_CONTROL,
                immutable=True,
            )
        )
        objects.append(
            SnapshotObject(
                key=f"{prefix}{LATEST_NAME}",
                body=encoded.body,
                digest=encoded.digest,
                cache_control=LATEST_CACHE_CONTROL,
                immutable=False,
            )
        )
    return objects


class SnapshotPublisher:
    """Publishes an environment's server and client snapshots through a writer, if there is one."""

    def __init__(self, writer: SnapshotWriter | None) -> None:
        """Bind the publisher to a writer.

        Args:
            writer: The writer, or ``None`` to skip publishing.
        """
        self.writer = writer

    @classmethod
    def from_settings(cls) -> "SnapshotPublisher":
        """Build the publisher the settings describe.

        Returns:
            A publisher writing to the configured snapshot bucket, or one that skips
            publishing when no bucket is configured.
        """
        bucket = get_settings().snapshot_bucket
        return cls(S3SnapshotWriter(bucket) if bucket else None)

    @property
    def enabled(self) -> bool:
        """Whether publishing writes anything."""
        return self.writer is not None

    async def publish(
        self,
        org_id: str,
        project_key: str,
        environment_key: str,
        flags: Iterable[tuple[Flag, FlagEnvironment]],
        tokens: SnapshotTokens,
    ) -> None:
        """Publish one environment's snapshots, logging rather than raising a failed write.

        Args:
            org_id: The org.
            project_key: The project.
            environment_key: The environment.
            flags: Every flag of the project, archived ones included, with its configuration here.
            tokens: The environment's snapshot tokens, one in each variant's path.
        """
        where = {"org_id": org_id, "project_key": project_key, "environment_key": environment_key}
        if self.writer is None:
            logger.info("No snapshot bucket is configured; skipping the snapshot publish.", extra=where)
            return
        try:
            for snapshot_object in snapshot_objects(org_id, project_key, environment_key, flags, tokens):
                await self.writer.put(snapshot_object)
        except Exception:
            logger.exception("Publishing the config snapshot failed; the next flag change republishes it.", extra=where)

    async def retire(
        self, org_id: str, project_key: str, environment_key: str, variant: SnapshotVariant, token: str
    ) -> None:
        """Delete a rotated-out token's ``latest.json``, so the old CDN path stops answering.

        Its content-addressed copies stay until the bucket's lifecycle rule expires them; they
        only ever hold config the old token's holders could already read. A failed delete is
        logged rather than raised.

        Args:
            org_id: The org.
            project_key: The project.
            environment_key: The environment.
            variant: The variant whose token was rotated.
            token: The rotated-out token.
        """
        if self.writer is None:
            return
        where = {"org_id": org_id, "project_key": project_key, "environment_key": environment_key, "variant": variant}
        try:
            await self.writer.delete(latest_key(org_id, project_key, environment_key, variant, token))
        except Exception:
            logger.exception("Retiring a rotated snapshot path failed; its latest.json is still served.", extra=where)
