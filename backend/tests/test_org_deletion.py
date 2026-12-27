"""Tests for ``DELETE /v1/orgs/{org_id}``: the crypto-shred, the audit event and the hard delete."""

import asyncio
import logging
from collections.abc import Callable, Iterator
from datetime import datetime, timedelta
from http import HTTPStatus
from typing import Any

import boto3
import pytest
from boto3.dynamodb.conditions import Attr, Key
from fastapi import FastAPI
from fastapi.testclient import TestClient
from webbpulse.dynamodb import Repository
from webbpulse.tenancy.crypto import PooledKeyProvider, TenantKeyring
from webbpulse.tenancy.lifecycle import provision_org_key
from webbpulse.tenancy.store import DynamoKekStore
from webbpulse.testing import create_table

from app.config import get_settings
from app.erasure import OrgEraser
from app.erasure_sweep import PENDING_PARTITION
from app.main import create_app
from app.org_deletion import PRODUCT, Boto3Kms, default_keyring
from app.routes import caller_claims
from tests.conftest import OUTSIDER, OWNER, TEST_USER_HEADER, Tenancy, _test_claims
from tests.test_write_guard import OrgBilling

KEK_TABLE = "flagvane-test-keks"


@pytest.fixture
def kek_repo(dynamodb_resource: Any) -> Repository:
    """A moto key-store table."""
    create_table(dynamodb_resource, KEK_TABLE, range_key="sk")
    return Repository(KEK_TABLE)


@pytest.fixture
def keyring(kek_repo: Repository) -> TenantKeyring:
    """A keyring over the moto key store and a moto shared CMK."""
    cmk = boto3.client("kms", region_name="us-west-2").create_key()["KeyMetadata"]["Arn"]
    provider = PooledKeyProvider(Boto3Kms(), DynamoKekStore(kek_repo), product=PRODUCT, cmk_arn=cmk)
    return TenantKeyring(provider, product=PRODUCT, s3_cmk_arn=cmk)


@pytest.fixture
def deleting_app(tenancy: Tenancy, keyring: TenantKeyring) -> Iterator[FastAPI]:
    """The application with a keyring, so the deletion route is registered."""
    eraser = OrgEraser(flags=tenancy.flags, sdk_keys=tenancy.sdk_keys._repo)
    application = create_app(
        store=tenancy.store, directory=tenancy.directory, sdk_keys=tenancy.sdk_keys, keyring=keyring, eraser=eraser
    )
    application.dependency_overrides[caller_claims] = _test_claims
    yield application
    application.dependency_overrides.clear()


def _client(application: FastAPI, user_id: str) -> TestClient:
    """A client authenticated as one user."""
    return TestClient(application, headers={TEST_USER_HEADER: user_id})


def _seed(client: TestClient, org: str) -> None:
    """Create a project with an environment and an SDK key in an org."""
    project = f"/v1/orgs/{org}/projects/web"
    assert client.post(f"/v1/orgs/{org}/projects", json={"key": "web", "name": "Web"}).status_code == HTTPStatus.CREATED
    created = client.post(f"{project}/environments", json={"key": "production", "name": "Production"})
    assert created.status_code == HTTPStatus.CREATED
    minted = client.post(f"{project}/environments/production/sdk-keys", json={"name": "server", "kind": "server"})
    assert minted.status_code == HTTPStatus.CREATED


def _kek_sort_keys(kek_repo: Repository, org: str) -> list[str]:
    """The sort keys left of an org's KEK."""
    pages = kek_repo.query_pages(Key("pk").eq(f"{org}#KEK"), consistent=True)
    return [item["sk"] for item in kek_repo.iter_all(pages, reason="completeness-check")]


def test_an_owner_deletes_an_org_and_every_copy_of_its_data_goes(
    tenancy: Tenancy,
    keyring: TenantKeyring,
    kek_repo: Repository,
    deleting_app: FastAPI,
    caplog: pytest.LogCaptureFixture,
) -> None:
    org = tenancy.create_org("doomed")
    bystander = tenancy.create_org("bystander")
    asyncio.run(provision_org_key(org, directory=tenancy.directory, keyring=keyring))
    owner = _client(deleting_app, OWNER)
    _seed(owner, org)
    _seed(owner, bystander)

    with caplog.at_level(logging.INFO, logger="app.org_deletion"):
        response = owner.delete(f"/v1/orgs/{org}")

    assert response.status_code == HTTPStatus.OK
    body = response.json()
    assert body["org_id"] == org
    shredded_at = datetime.fromisoformat(body["shredded_at"])
    unrecoverable_by = datetime.fromisoformat(body["unrecoverable_by"])
    assert timedelta(0) < unrecoverable_by - shredded_at <= timedelta(days=30)
    assert _kek_sort_keys(kek_repo, org) == ["SHREDDED"]
    flags = tenancy.flags
    pages = flags.scan_pages(filter_expression=Attr("pk").begins_with(f"{org}#"), consistent=True)
    assert list(flags.iter_all(pages, reason="completeness-check")) == []
    assert tenancy.sdk_keys.list_for_tenant(org) == []
    assert len(tenancy.sdk_keys.list_for_tenant(bystander)) == 1
    deleted = asyncio.run(tenancy.directory.get_org(org))
    assert deleted is not None
    assert deleted.status == "deleted"
    assert owner.get(f"/v1/orgs/{org}/projects").status_code == HTTPStatus.NOT_FOUND
    assert owner.delete(f"/v1/orgs/{org}").status_code == HTTPStatus.NOT_FOUND
    assert owner.get(f"/v1/orgs/{bystander}/projects").status_code == HTTPStatus.OK
    [event] = [record for record in caplog.records if getattr(record, "action", None) == "org.deleted"]
    assert (getattr(event, "org_id", None), getattr(event, "actor", None)) == (org, OWNER)


@pytest.mark.parametrize("role", ["admin", "member", "viewer"])
def test_only_an_owner_may_delete_an_org(tenancy: Tenancy, deleting_app: FastAPI, role: Any) -> None:
    org = tenancy.create_org("kept")
    tenancy.add_member(org, OUTSIDER, role)

    response = _client(deleting_app, OUTSIDER).delete(f"/v1/orgs/{org}")

    assert response.status_code == HTTPStatus.FORBIDDEN
    kept = asyncio.run(tenancy.directory.get_org(org))
    assert kept is not None
    assert kept.status != "deleted"


def test_a_non_member_cannot_see_the_org_to_delete_it(tenancy: Tenancy, deleting_app: FastAPI) -> None:
    org = tenancy.create_org("kept")

    assert _client(deleting_app, OUTSIDER).delete(f"/v1/orgs/{org}").status_code == HTTPStatus.NOT_FOUND


def test_without_a_keyring_the_route_is_not_registered(
    tenancy: Tenancy, client_for: Callable[[str], TestClient]
) -> None:
    org = tenancy.create_org("kept")

    response = client_for(OWNER).delete(f"/v1/orgs/{org}")

    assert response.status_code in {HTTPStatus.NOT_FOUND, HTTPStatus.METHOD_NOT_ALLOWED}
    assert "delete" not in client_for(OWNER).get("/openapi.json").json()["paths"].get("/v1/orgs/{org_id}", {})


@pytest.mark.usefixtures("tenancy")
def test_the_keyring_is_built_only_when_its_store_and_key_are_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    assert default_keyring(get_settings()) is None
    monkeypatch.setenv("KEK_STORE_TABLE", KEK_TABLE)
    get_settings.cache_clear()
    assert default_keyring(get_settings()) is None
    monkeypatch.setenv("TENANT_CMK_ARN", "arn:aws:kms:us-west-2:111111111111:key/test")
    get_settings.cache_clear()
    assert isinstance(default_keyring(get_settings()), TenantKeyring)


@pytest.mark.parametrize("suspended", [False, True])
def test_an_owner_deletes_a_lapsed_org(
    tenancy: Tenancy, keyring: TenantKeyring, kek_repo: Repository, deleting_app: FastAPI, *, suspended: bool
) -> None:
    """An owner deletes an org whose subscription lapsed, suspended or not, though its writes are refused."""
    org = tenancy.create_org("lapsed")
    asyncio.run(provision_org_key(org, directory=tenancy.directory, keyring=keyring))
    billing = OrgBilling(tenancy, org)
    billing.put("unpaid")
    if suspended:
        billing.suspend("billing")
    owner = _client(deleting_app, OWNER)
    assert owner.post(f"/v1/orgs/{org}/projects", json={"key": "web", "name": "Web"}).status_code in {
        HTTPStatus.PAYMENT_REQUIRED,
        HTTPStatus.FORBIDDEN,
    }

    response = owner.delete(f"/v1/orgs/{org}")

    assert response.status_code == HTTPStatus.OK
    assert _kek_sort_keys(kek_repo, org) == ["SHREDDED"]
    deleted = asyncio.run(tenancy.directory.get_org(org))
    assert deleted is not None
    assert deleted.status == "deleted"


def test_only_an_owner_may_delete_a_suspended_org(tenancy: Tenancy, deleting_app: FastAPI) -> None:
    """Lifting the suspension refusal for deletion still refuses an admin with 403 and a stranger with 404."""
    org = tenancy.create_org("lapsed")
    tenancy.add_member(org, OUTSIDER, "admin")
    OrgBilling(tenancy, org).suspend("billing")

    assert _client(deleting_app, OUTSIDER).delete(f"/v1/orgs/{org}").status_code == HTTPStatus.FORBIDDEN
    assert _client(deleting_app, "user-stranger").delete(f"/v1/orgs/{org}").status_code == HTTPStatus.NOT_FOUND
    kept = asyncio.run(tenancy.directory.get_org(org))
    assert kept is not None
    assert kept.status == "suspended"


def test_a_created_org_gets_a_kek_that_its_deletion_shreds(
    tenancy: Tenancy, kek_repo: Repository, deleting_app: FastAPI
) -> None:
    """``POST /v1/orgs`` provisions the new org's KEK and records its version, so deleting it shreds a key."""
    owner = _client(deleting_app, OWNER)

    created = owner.post("/v1/orgs", json={"name": "Acme", "slug": "acme"})

    assert created.status_code == HTTPStatus.CREATED
    org = created.json()["org_id"]
    assert _kek_sort_keys(kek_repo, org) == ["0001"]
    stored = asyncio.run(tenancy.directory.get_org(org))
    assert stored is not None
    assert stored.kek_version == 1
    assert owner.delete(f"/v1/orgs/{org}").status_code == HTTPStatus.OK
    assert _kek_sort_keys(kek_repo, org) == ["SHREDDED"]


def test_without_a_keyring_a_created_org_has_no_kek(tenancy: Tenancy, client_for: Callable[[str], TestClient]) -> None:
    """An app built without a keyring still creates orgs, and records no KEK version on them."""
    created = client_for(OWNER).post("/v1/orgs", json={"name": "Acme", "slug": "acme"})

    assert created.status_code == HTTPStatus.CREATED
    stored = asyncio.run(tenancy.directory.get_org(created.json()["org_id"]))
    assert stored is not None
    assert stored.kek_version is None


def test_a_deletion_lists_the_org_for_the_erasure_sweep_even_when_its_purge_fails(
    tenancy: Tenancy, keyring: TenantKeyring, monkeypatch: pytest.MonkeyPatch
) -> None:
    org = tenancy.create_org("doomed")
    asyncio.run(provision_org_key(org, directory=tenancy.directory, keyring=keyring))
    eraser = OrgEraser(flags=tenancy.flags, sdk_keys=tenancy.sdk_keys._repo)

    def fail(_: str) -> int:
        msg = "throttled"
        raise RuntimeError(msg)

    monkeypatch.setattr(eraser, "erase_flag_items", fail)
    application = create_app(
        store=tenancy.store, directory=tenancy.directory, sdk_keys=tenancy.sdk_keys, keyring=keyring, eraser=eraser
    )
    application.dependency_overrides[caller_claims] = _test_claims

    response = _client(application, OWNER).delete(f"/v1/orgs/{org}")

    assert response.status_code == HTTPStatus.OK
    pages = tenancy.flags.query_pages(Key("pk").eq(PENDING_PARTITION), consistent=True)
    assert [item["sk"] for item in tenancy.flags.iter_all(pages, reason="completeness-check")] == [org]
