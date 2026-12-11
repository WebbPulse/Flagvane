"""Tests for config snapshots: ``GET /v1/config``, its ETags, and publishing to S3 on every flag change."""

import asyncio
import hashlib
import json
import logging
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from http import HTTPStatus
from typing import TYPE_CHECKING, Any, Final

import boto3
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from flagvane import parse_snapshot
from jsonschema import Draft202012Validator
from webbpulse.tenancy.core import OrgId
from webbpulse.tenancy.store import OrgScopedRepository

from app.config import get_settings
from app.main import create_app
from app.models import Flag, FlagEnvironment, Serve, Targeting
from app.publisher import (
    IMMUTABLE_CACHE_CONTROL,
    LATEST_CACHE_CONTROL,
    S3SnapshotWriter,
    SnapshotObject,
    SnapshotPublisher,
)
from app.snapshot import encode_snapshot, environment_snapshot
from app.store import FlagStore
from tests.conformance import SPEC
from tests.conftest import OWNER, Tenancy

if TYPE_CHECKING:
    from flagvane.evaluation import SegmentConfig

type Json = dict[str, Any]

CONFIG: Final = "/v1/config"
VALIDATOR: Final = Draft202012Validator(json.loads((SPEC / "snapshot" / "schema.json").read_text(encoding="utf-8")))
TARGETING: Final[Json] = {"off_variation": 1, "fallthrough": {"variation": 0}}


class RecordingWriter:
    """An in-memory snapshot writer that keeps every object, like a versioned bucket."""

    def __init__(self) -> None:
        """Start with an empty bucket."""
        self.writes: list[SnapshotObject] = []
        self.objects: dict[str, bytes] = {}
        self.failing = False

    async def put(self, snapshot_object: SnapshotObject) -> None:
        """Keep one object, refusing to replace a content-addressed one.

        Args:
            snapshot_object: The object.

        Raises:
            OSError: When the writer is set to fail.
        """
        if self.failing:
            msg = "The bucket is unavailable."
            raise OSError(msg)
        self.writes.append(snapshot_object)
        if snapshot_object.immutable and snapshot_object.key in self.objects:
            return
        self.objects[snapshot_object.key] = snapshot_object.body

    def written_keys(self) -> set[str]:
        """The keys written so far.

        Returns:
            The distinct object keys.
        """
        return {snapshot_object.key for snapshot_object in self.writes}


@pytest.fixture
def writer() -> RecordingWriter:
    """The in-memory writer the application publishes to.

    Returns:
        The writer.
    """
    return RecordingWriter()


@pytest.fixture
def application(tenancy: Tenancy, writer: RecordingWriter) -> FastAPI:
    """The application over the test tables, publishing snapshots to the in-memory writer.

    Args:
        tenancy: The test tables and stores.
        writer: The in-memory writer.

    Returns:
        The application.
    """
    store = FlagStore(OrgScopedRepository(tenancy.flags), publisher=SnapshotPublisher(writer))
    return create_app(store=store, directory=tenancy.directory, sdk_keys=tenancy.sdk_keys)


@pytest.fixture
def owner(client_for: Callable[[str], TestClient]) -> TestClient:
    """A client authenticated as the org owner.

    Args:
        client_for: Builds authenticated clients.

    Returns:
        The client.
    """
    return client_for(OWNER)


@pytest.fixture
def sdk(application: FastAPI) -> Iterator[TestClient]:
    """A client carrying no user session, as an SDK calls the API.

    Args:
        application: The application under test.

    Yields:
        The client.
    """
    with TestClient(application) as client:
        yield client


class Project:
    """A project ``web`` with ``production`` and ``staging`` environments in a fresh org."""

    def __init__(self, owner: TestClient, org: OrgId) -> None:
        """Create the project and its environments.

        Args:
            owner: A client authenticated as the org owner.
            org: The org.
        """
        self.owner = owner
        self.org = org
        self.path = f"/v1/orgs/{org}/projects/web"
        assert owner.post(f"/v1/orgs/{org}/projects", json={"key": "web", "name": "Web"}).status_code == (
            HTTPStatus.CREATED
        )
        for environment in ("production", "staging"):
            created = owner.post(f"{self.path}/environments", json={"key": environment, "name": environment})
            assert created.status_code == HTTPStatus.CREATED

    def flag(self, key: str, *, client_side: bool = False) -> None:
        """Create a boolean flag.

        Args:
            key: The flag key.
            client_side: Whether client keys may read it.
        """
        created = self.owner.post(
            f"{self.path}/flags",
            json={
                "key": key,
                "name": key,
                "kind": "boolean",
                "client_side": client_side,
                "variations": [{"value": True}, {"value": False}],
                "defaults": {"on_variation": 0, "off_variation": 1},
            },
        )
        assert created.status_code == HTTPStatus.CREATED, created.text

    def turn_on(self, key: str, environment: str = "production") -> None:
        """Save a flag's targeting, on, in one environment.

        Args:
            key: The flag key.
            environment: The environment.
        """
        path = f"{self.path}/flags/{key}/environments/{environment}"
        version = self.owner.get(path).json()["version"]
        saved = self.owner.put(path, json={"version": version, "on": True, "targeting": TARGETING})
        assert saved.status_code == HTTPStatus.OK, saved.text

    def key(self, kind: str = "server", environment: str = "production") -> str:
        """Mint an SDK key.

        Args:
            kind: ``server`` or ``client``.
            environment: The environment it reads.

        Returns:
            Its secret.
        """
        minted = self.owner.post(f"{self.path}/environments/{environment}/sdk-keys", json={"kind": kind, "name": "Key"})
        assert minted.status_code == HTTPStatus.CREATED
        secret: str = minted.json()["secret"]
        return secret


@pytest.fixture
def project(tenancy: Tenancy, owner: TestClient) -> Project:
    """A seeded project in an org owned by `OWNER`.

    Args:
        tenancy: The test tables and stores.
        owner: A client authenticated as the org owner.

    Returns:
        The project.
    """
    return Project(owner, tenancy.create_org("acme"))


def _bearer(secret: str, **headers: str) -> dict[str, str]:
    """Request headers presenting an SDK key.

    Args:
        secret: The key.
        headers: More headers, with underscores for dashes.

    Returns:
        The headers.
    """
    return {"Authorization": f"Bearer {secret}", **{name.replace("_", "-"): value for name, value in headers.items()}}


def test_a_server_key_gets_every_live_flag_with_a_content_addressed_etag(project: Project, sdk: TestClient) -> None:
    """The snapshot is schema-valid, parses in the SDK, and its ETag is the SHA-256 of its body."""
    project.flag("checkout")
    project.flag("banner", client_side=True)
    project.flag("retired")
    project.turn_on("checkout")
    project.owner.post(f"{project.path}/flags/retired/archive", json={"version": 1})

    response = sdk.get(CONFIG, headers=_bearer(project.key()))

    assert response.status_code == HTTPStatus.OK
    assert response.headers["etag"] == f'"{hashlib.sha256(response.content).hexdigest()}"'
    assert response.headers["cache-control"] == "private, no-cache"
    body = response.json()
    VALIDATOR.validate(body)
    assert sorted(body["flags"]) == ["banner", "checkout"]
    assert body["flags"]["checkout"]["on"] is True
    parsed = parse_snapshot(response.content)
    assert (parsed.project, parsed.environment) == ("web", "production")


def test_a_client_key_gets_only_client_side_flags(project: Project, sdk: TestClient) -> None:
    """Server-only flags never reach a client key, and the two variants have different ETags."""
    project.flag("checkout")
    project.flag("banner", client_side=True)

    client = sdk.get(CONFIG, headers=_bearer(project.key("client")))
    server = sdk.get(CONFIG, headers=_bearer(project.key("server")))

    assert client.status_code == HTTPStatus.OK
    VALIDATOR.validate(client.json())
    assert list(client.json()["flags"]) == ["banner"]
    assert client.headers["etag"] != server.headers["etag"]
    assert client.json()["version"] == server.json()["version"]


@pytest.mark.parametrize("header", ["{etag}", "W/{etag}", '"other", {etag}', "*"])
def test_a_matching_if_none_match_gets_304_without_a_body(project: Project, sdk: TestClient, header: str) -> None:
    """An unchanged config answers a conditional poll with 304 and the same ETag."""
    project.flag("checkout")
    secret = project.key()
    etag = sdk.get(CONFIG, headers=_bearer(secret)).headers["etag"]

    response = sdk.get(CONFIG, headers=_bearer(secret, if_none_match=header.format(etag=etag)))

    assert response.status_code == HTTPStatus.NOT_MODIFIED
    assert response.content == b""
    assert response.headers["etag"] == etag


def test_a_flag_change_changes_the_etag_and_grows_the_version(project: Project, sdk: TestClient) -> None:
    """A poll after a change gets the new snapshot with a larger version, not a 304."""
    project.flag("checkout")
    secret = project.key()
    first = sdk.get(CONFIG, headers=_bearer(secret))

    project.turn_on("checkout")
    second = sdk.get(CONFIG, headers=_bearer(secret, if_none_match=first.headers["etag"]))

    assert second.status_code == HTTPStatus.OK
    assert second.headers["etag"] != first.headers["etag"]
    assert second.json()["version"] > first.json()["version"]


def test_a_change_in_another_environment_keeps_the_etag(project: Project, sdk: TestClient) -> None:
    """Saving staging leaves the production snapshot, and so its ETag, unchanged."""
    project.flag("checkout")
    secret = project.key()
    etag = sdk.get(CONFIG, headers=_bearer(secret)).headers["etag"]

    project.turn_on("checkout", environment="staging")

    assert sdk.get(CONFIG, headers=_bearer(secret, if_none_match=etag)).status_code == HTTPStatus.NOT_MODIFIED


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer not-a-key"}])
def test_a_missing_or_unknown_key_is_unauthenticated(
    project: Project, sdk: TestClient, headers: dict[str, str]
) -> None:
    """Without a valid key the route answers 401 with a bearer challenge."""
    project.flag("checkout")

    response = sdk.get(CONFIG, headers=headers)

    assert response.status_code == HTTPStatus.UNAUTHORIZED
    assert response.headers["www-authenticate"] == "Bearer"


def test_a_key_for_an_archived_environment_is_unauthenticated(project: Project, sdk: TestClient) -> None:
    """Archiving the environment stops its keys from reading its config."""
    secret = project.key(environment="staging")
    project.owner.post(f"{project.path}/environments/staging/archive", json={"version": 1})

    assert sdk.get(CONFIG, headers=_bearer(secret)).status_code == HTTPStatus.UNAUTHORIZED


def test_the_openapi_document_lists_the_config_route(sdk: TestClient) -> None:
    """The config route is documented."""
    assert CONFIG in sdk.get("/openapi.json").json()["paths"]


def _latest(writer: RecordingWriter, org: OrgId, environment: str, variant: str) -> Json:
    """The current published snapshot of one environment variant.

    Args:
        writer: The in-memory writer.
        org: The org.
        environment: The environment.
        variant: ``server`` or ``client``.

    Returns:
        The decoded snapshot.
    """
    decoded: Json = json.loads(writer.objects[f"snapshots/v1/{org}/web/{environment}/{variant}/latest.json"])
    return decoded


def test_a_flag_change_publishes_both_variants_of_every_live_environment(
    project: Project, writer: RecordingWriter, sdk: TestClient
) -> None:
    """Creating a flag publishes server and client snapshots matching what the config route serves."""
    project.owner.post(f"{project.path}/environments/staging/archive", json={"version": 1})
    writer.writes.clear()

    project.flag("checkout")
    project.flag("banner", client_side=True)

    prefixes = {key.rsplit("/", 1)[0] for key in writer.written_keys()}
    assert prefixes == {f"snapshots/v1/{project.org}/web/production/{variant}" for variant in ("server", "client")}
    assert sorted(_latest(writer, project.org, "production", "server")["flags"]) == ["banner", "checkout"]
    assert list(_latest(writer, project.org, "production", "client")["flags"]) == ["banner"]
    served = sdk.get(CONFIG, headers=_bearer(project.key()))
    assert writer.objects[f"snapshots/v1/{project.org}/web/production/server/latest.json"] == served.content


def test_published_objects_are_content_addressed_with_cache_headers(project: Project, writer: RecordingWriter) -> None:
    """Each variant is written as an immutable ``<sha256>.json`` and a short-lived ``latest.json``."""
    project.flag("checkout")

    for snapshot_object in writer.writes:
        digest = hashlib.sha256(snapshot_object.body).hexdigest()
        assert snapshot_object.digest == digest
        if snapshot_object.immutable:
            assert snapshot_object.key.endswith(f"/{digest}.json")
            assert snapshot_object.cache_control == IMMUTABLE_CACHE_CONTROL
        else:
            assert snapshot_object.key.endswith("/latest.json")
            assert snapshot_object.cache_control == LATEST_CACHE_CONTROL


def test_a_configuration_change_publishes_only_its_environment_and_keeps_history(
    project: Project, writer: RecordingWriter
) -> None:
    """Saving production republishes production alone; each version stays under its own content key."""
    project.flag("checkout")
    before = set(writer.objects)
    writer.writes.clear()

    project.turn_on("checkout")

    assert all("/production/" in key for key in writer.written_keys())
    assert before < set(writer.objects)
    assert _latest(writer, project.org, "production", "server")["flags"]["checkout"]["on"] is True


def test_republishing_an_unchanged_config_writes_the_same_objects(project: Project, writer: RecordingWriter) -> None:
    """Restoring an environment republishes it; an unchanged config maps to the same object keys."""
    project.flag("checkout")
    first = dict(writer.objects)
    project.owner.post(f"{project.path}/environments/staging/archive", json={"version": 1})
    writer.writes.clear()

    restored = project.owner.post(f"{project.path}/environments/staging/restore", json={"version": 2})

    assert restored.status_code == HTTPStatus.OK, restored.text
    assert writer.written_keys() <= set(first)
    assert {key: writer.objects[key] for key in first} == first


def test_a_failed_publish_does_not_fail_the_change(
    project: Project, writer: RecordingWriter, caplog: pytest.LogCaptureFixture
) -> None:
    """The flag change commits and the failure is logged; the next change republishes."""
    writer.failing = True

    with caplog.at_level(logging.ERROR):
        project.flag("checkout")

    assert project.owner.get(f"{project.path}/flags/checkout").status_code == HTTPStatus.OK
    assert "Publishing the config snapshot failed" in caplog.text
    writer.failing = False
    project.turn_on("checkout")
    assert "checkout" in _latest(writer, project.org, "production", "server")["flags"]


def test_without_a_bucket_publishing_is_skipped_with_a_log_line(caplog: pytest.LogCaptureFixture) -> None:
    """A publisher with no writer reports itself disabled and logs instead of writing."""
    publisher = SnapshotPublisher(None)

    with caplog.at_level(logging.INFO):
        asyncio.run(publisher.publish("org", "web", "production", []))

    assert publisher.enabled is False
    assert "No snapshot bucket is configured" in caplog.text


def test_the_settings_bucket_enables_publishing(monkeypatch: pytest.MonkeyPatch, aws_credentials: None) -> None:
    """Setting ``SNAPSHOT_BUCKET`` makes the default publisher write to S3."""
    assert aws_credentials is None
    monkeypatch.setenv("SNAPSHOT_BUCKET", "flagvane-test-snapshots")
    get_settings.cache_clear()
    try:
        publisher = SnapshotPublisher.from_settings()
    finally:
        get_settings.cache_clear()

    assert isinstance(publisher.writer, S3SnapshotWriter)
    assert publisher.writer.bucket == "flagvane-test-snapshots"


def test_the_s3_writer_keeps_content_addressed_objects_and_replaces_latest(dynamodb_resource: object) -> None:
    """Rewriting a content-addressed object is a no-op, not an error; ``latest.json`` is replaced."""
    assert dynamodb_resource is not None
    s3 = boto3.client("s3", region_name="us-west-2")
    s3.create_bucket(Bucket="snapshots", CreateBucketConfiguration={"LocationConstraint": "us-west-2"})
    writer = S3SnapshotWriter("snapshots")

    def obj(key: str, body: bytes, *, immutable: bool) -> SnapshotObject:
        """Build a snapshot object.

        Args:
            key: Its key.
            body: Its bytes.
            immutable: Whether it is content-addressed.

        Returns:
            The object.
        """
        return SnapshotObject(
            key=key,
            body=body,
            digest=hashlib.sha256(body).hexdigest(),
            cache_control=IMMUTABLE_CACHE_CONTROL if immutable else LATEST_CACHE_CONTROL,
            immutable=immutable,
        )

    asyncio.run(writer.put(obj("a.json", b"{}", immutable=True)))
    asyncio.run(writer.put(obj("a.json", b"[]", immutable=True)))
    asyncio.run(writer.put(obj("latest.json", b"{}", immutable=False)))
    asyncio.run(writer.put(obj("latest.json", b"[]", immutable=False)))

    kept = s3.get_object(Bucket="snapshots", Key="a.json")
    assert kept["Body"].read() == b"{}"
    assert kept["CacheControl"] == IMMUTABLE_CACHE_CONTROL
    assert kept["ContentType"] == "application/json"
    assert kept["Metadata"] == {"sha256": hashlib.sha256(b"{}").hexdigest()}
    assert s3.get_object(Bucket="snapshots", Key="latest.json")["Body"].read() == b"[]"


def _stored_flag(key: str, *, client_side: bool, archived: bool = False, version: int = 1) -> Flag:
    """A stored boolean flag.

    Args:
        key: The flag key.
        client_side: Whether client keys may read it.
        archived: Whether it is archived.
        version: Its definition version.

    Returns:
        The flag.
    """
    moment = datetime(2026, 1, 1, tzinfo=UTC)
    return Flag.model_validate(
        {
            "key": key,
            "name": key,
            "description": "",
            "version": version,
            "archived": archived,
            "created_at": moment,
            "updated_at": moment,
            "project_key": "web",
            "kind": "boolean",
            "variations": [{"value": True}, {"value": False}],
            "defaults": {"on_variation": 0, "off_variation": 1},
            "client_side": client_side,
            "tags": [],
            "salt": "abc123",
        }
    )


def _configuration(key: str, version: int) -> FlagEnvironment:
    """A flag's configuration in production.

    Args:
        key: The flag key.
        version: The configuration version.

    Returns:
        The configuration.
    """
    return FlagEnvironment(
        project_key="web",
        environment_key="production",
        flag_key=key,
        on=True,
        targeting=Targeting(off_variation=1, fallthrough=Serve(variation=0)),
        version=version,
        updated_at=None,
    )


def test_the_client_snapshot_strips_segment_member_lists() -> None:
    """A client snapshot keeps a segment's rules but not who is included or excluded."""
    segment: SegmentConfig = {
        "key": "beta",
        "context_kind": "user",
        "included": ["u-1"],
        "excluded": ["u-2"],
        "rules": [{"id": "staff", "clauses": [{"attribute": "email", "op": "ends_with", "values": ["@x.io"]}]}],
    }

    client = environment_snapshot("web", "production", [], "client", [segment])
    server = environment_snapshot("web", "production", [], "server", [segment])

    assert client["segments"] == {"beta": {"key": "beta", "context_kind": "user", "rules": segment["rules"]}}
    assert server["segments"] == {"beta": segment}
    VALIDATOR.validate(client)


def test_the_snapshot_version_sums_every_flag_version_archived_ones_included() -> None:
    """Every definition and configuration change grows the version, so archiving does too."""
    flags = [
        (_stored_flag("live", client_side=True, version=3), _configuration("live", 4)),
        (_stored_flag("gone", client_side=False, archived=True, version=2), _configuration("gone", 5)),
    ]

    snapshot = environment_snapshot("web", "production", flags, "server")

    assert snapshot["version"] == 3 + 4 + 2 + 5
    assert list(snapshot["flags"]) == ["live"]


def test_encoding_is_canonical() -> None:
    """Equal snapshots encode to equal bytes and digests, whatever order their flags came in."""
    first = (_stored_flag("a", client_side=True), _configuration("a", 1))
    second = (_stored_flag("b", client_side=True), _configuration("b", 1))

    forward = encode_snapshot(environment_snapshot("web", "production", [first, second], "server"))
    backward = encode_snapshot(environment_snapshot("web", "production", [second, first], "server"))

    assert forward == backward
    assert forward.etag == f'"{hashlib.sha256(forward.body).hexdigest()}"'
    assert b" " not in forward.body
