"""Tests for per-environment SDK keys: minting, listing, revoking and resolving."""

import asyncio
import hashlib
from collections.abc import Callable
from http import HTTPStatus
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from webbpulse.identity.api_keys import mint
from webbpulse.tenancy.core import OrgId
from webbpulse.testing import assert_api_key_store_contract

from app.models import Flag
from app.routes import SDK_KEYS_STATE
from app.sdk_keys import SdkKeyService, SdkPrincipal
from tests.conftest import OUTSIDER, OWNER, Tenancy

type Json = dict[str, Any]


def _flag(key: str, *, client_side: bool) -> Json:
    """A boolean flag body.

    Args:
        key: The flag key.
        client_side: Whether client keys may read it.

    Returns:
        The body.
    """
    return {
        "key": key,
        "name": key,
        "kind": "boolean",
        "client_side": client_side,
        "variations": [{"value": True}, {"value": False}],
        "defaults": {"on_variation": 0, "off_variation": 1},
    }


@pytest.fixture
def org(tenancy: Tenancy) -> OrgId:
    """An org owned by `OWNER`.

    Args:
        tenancy: The test tables and stores.

    Returns:
        The org's id.
    """
    return tenancy.create_org("acme")


@pytest.fixture
def owner(client_for: Callable[[str], TestClient]) -> TestClient:
    """A client authenticated as `OWNER`.

    Args:
        client_for: Builds authenticated clients.

    Returns:
        The client.
    """
    return client_for(OWNER)


def _seed(client: TestClient, org: OrgId) -> str:
    """Create project ``web`` with environments ``production`` and ``staging`` in an org.

    Args:
        client: A client allowed to write in the org.
        org: The org.

    Returns:
        The project's path.
    """
    project = f"/v1/orgs/{org}/projects/web"
    assert client.post(f"/v1/orgs/{org}/projects", json={"key": "web", "name": "Web"}).status_code == HTTPStatus.CREATED
    for environment in ("production", "staging"):
        created = client.post(f"{project}/environments", json={"key": environment, "name": environment})
        assert created.status_code == HTTPStatus.CREATED
    return project


@pytest.fixture
def keys_path(owner: TestClient, org: OrgId) -> str:
    """The SDK keys path of the seeded ``production`` environment.

    Args:
        owner: A client authenticated as the org owner.
        org: The org.

    Returns:
        The path.
    """
    return f"{_seed(owner, org)}/environments/production/sdk-keys"


def _service(application: FastAPI) -> SdkKeyService:
    """The application's SDK key service.

    Args:
        application: The application under test.

    Returns:
        The service.
    """
    service: SdkKeyService = getattr(application.state, SDK_KEYS_STATE)
    return service


def _resolve(application: FastAPI, secret: str) -> SdkPrincipal | None:
    """Resolve a presented key through the application's service.

    Args:
        application: The application under test.
        secret: The presented key.

    Returns:
        The principal, or ``None``.
    """
    return asyncio.run(_service(application).resolve(secret))


def test_minting_returns_the_secret_once_and_lists_without_it(owner: TestClient, keys_path: str) -> None:
    """The mint response carries the secret; the listing never does."""
    minted = owner.post(keys_path, json={"kind": "server", "name": "Backend"})

    assert minted.status_code == HTTPStatus.CREATED
    body = minted.json()
    assert body["secret"].startswith(body["prefix"])
    assert body["kind"] == "server"
    assert body["created_by"] == OWNER
    assert body["revoked_at"] is None
    assert (body["project_key"], body["environment_key"]) == ("web", "production")

    listed = owner.get(keys_path).json()["items"]
    assert [key["id"] for key in listed] == [body["id"]]
    assert "secret" not in listed[0]
    assert body["secret"] not in str(listed)


def test_only_the_hash_of_a_key_is_stored(tenancy: Tenancy, owner: TestClient, org: OrgId, keys_path: str) -> None:
    """The stored row holds the key's SHA-256, never the key."""
    secret = owner.post(keys_path, json={"kind": "client", "name": "Browser"}).json()["secret"]

    rows = tenancy.sdk_keys.list_for_tenant(org)
    assert [row.key_hash for row in rows] == [hashlib.sha256(secret.encode()).hexdigest()]
    assert secret not in repr(rows)


def test_a_key_resolves_to_its_environment(application: FastAPI, owner: TestClient, org: OrgId, keys_path: str) -> None:
    """A presented key resolves to the org, project, environment and kind it was minted for."""
    server = owner.post(keys_path, json={"kind": "server", "name": "Backend"}).json()["secret"]
    client = owner.post(keys_path, json={"kind": "client", "name": "Browser"}).json()["secret"]

    assert _resolve(application, server) == SdkPrincipal(org, "web", "production", "server")
    assert _resolve(application, client) == SdkPrincipal(org, "web", "production", "client")


def test_a_client_key_reads_only_client_side_flags(
    application: FastAPI, owner: TestClient, org: OrgId, keys_path: str
) -> None:
    """A server key reads every flag; a client key only those marked client-side."""
    project = f"/v1/orgs/{org}/projects/web"
    for key, client_side in (("private", False), ("public", True)):
        assert (
            owner.post(f"{project}/flags", json=_flag(key, client_side=client_side)).status_code == HTTPStatus.CREATED
        )
    flags = [Flag.model_validate(owner.get(f"{project}/flags/{key}").json()) for key in ("private", "public")]
    server = _resolve(application, owner.post(keys_path, json={"kind": "server", "name": "S"}).json()["secret"])
    client = _resolve(application, owner.post(keys_path, json={"kind": "client", "name": "C"}).json()["secret"])

    assert server is not None
    assert client is not None
    assert [flag.key for flag in server.readable(flags)] == ["private", "public"]
    assert [flag.key for flag in client.readable(flags)] == ["public"]


def test_a_revoked_key_stops_resolving_at_once(application: FastAPI, owner: TestClient, keys_path: str) -> None:
    """Revoking marks the key revoked and it no longer resolves; revoking again changes nothing."""
    minted = owner.post(keys_path, json={"kind": "server", "name": "Backend"}).json()

    revoked = owner.post(f"{keys_path}/{minted['id']}/revoke")
    again = owner.post(f"{keys_path}/{minted['id']}/revoke")

    assert revoked.status_code == HTTPStatus.OK
    assert revoked.json()["revoked_at"] is not None
    assert again.json()["revoked_at"] == revoked.json()["revoked_at"]
    assert _resolve(application, minted["secret"]) is None
    assert owner.get(keys_path).json()["items"][0]["revoked_at"] == revoked.json()["revoked_at"]


def test_a_key_is_revoked_only_through_its_own_environment(owner: TestClient, keys_path: str) -> None:
    """A key id addressed through another environment is a 404 and the key keeps working."""
    minted = owner.post(keys_path, json={"kind": "server", "name": "Backend"}).json()
    staging = keys_path.replace("/production/", "/staging/")

    assert owner.post(f"{staging}/{minted['id']}/revoke").status_code == HTTPStatus.NOT_FOUND
    assert owner.post(f"{keys_path}/{'0' * 32}/revoke").status_code == HTTPStatus.NOT_FOUND
    assert owner.get(staging).json()["items"] == []
    assert owner.get(keys_path).json()["items"][0]["revoked_at"] is None


def test_another_orgs_keys_are_not_found(
    tenancy: Tenancy, client_for: Callable[[str], TestClient], owner: TestClient, keys_path: str
) -> None:
    """Keys cannot be listed, minted or revoked across orgs, even by a member of both."""
    minted = owner.post(keys_path, json={"kind": "server", "name": "Backend"}).json()
    other = tenancy.create_org("globex")
    other_keys = f"{_seed(owner, other)}/environments/production/sdk-keys"
    outsider = client_for(OUTSIDER)

    assert owner.post(f"{other_keys}/{minted['id']}/revoke").status_code == HTTPStatus.NOT_FOUND
    assert owner.get(other_keys).json()["items"] == []
    assert outsider.get(keys_path).status_code == HTTPStatus.NOT_FOUND
    assert outsider.post(keys_path, json={"kind": "server", "name": "X"}).status_code == HTTPStatus.NOT_FOUND
    assert owner.get(keys_path).json()["items"][0]["revoked_at"] is None


def test_a_viewer_lists_keys_but_cannot_mint_or_revoke(
    tenancy: Tenancy, client_for: Callable[[str], TestClient], owner: TestClient, org: OrgId, keys_path: str
) -> None:
    """Listing needs read access; minting and revoking need write access."""
    minted = owner.post(keys_path, json={"kind": "server", "name": "Backend"}).json()
    tenancy.add_member(org, "user-viewer", "viewer")
    viewer = client_for("user-viewer")

    assert viewer.get(keys_path).status_code == HTTPStatus.OK
    assert viewer.post(keys_path, json={"kind": "client", "name": "X"}).status_code == HTTPStatus.FORBIDDEN
    assert viewer.post(f"{keys_path}/{minted['id']}/revoke").status_code == HTTPStatus.FORBIDDEN


def test_keys_are_minted_only_for_live_environments(owner: TestClient, org: OrgId, keys_path: str) -> None:
    """An unknown environment is a 404 and an archived one a 409."""
    project = f"/v1/orgs/{org}/projects/web"
    unknown = f"{project}/environments/nowhere/sdk-keys"
    assert owner.post(project + "/environments/staging/archive", json={"version": 1}).status_code == HTTPStatus.OK
    archived = keys_path.replace("/production/", "/staging/")

    assert owner.post(unknown, json={"kind": "server", "name": "X"}).status_code == HTTPStatus.NOT_FOUND
    assert owner.get(unknown).status_code == HTTPStatus.NOT_FOUND
    assert owner.post(archived, json={"kind": "server", "name": "X"}).status_code == HTTPStatus.CONFLICT


@pytest.mark.parametrize(
    "body",
    [
        {"kind": "admin", "name": "X"},
        {"kind": "server", "name": ""},
        {"kind": "server"},
        {"kind": "server", "name": "X", "scopes": ["data:write"]},
    ],
)
def test_malformed_mint_requests_are_refused(owner: TestClient, keys_path: str, body: Json) -> None:
    """Only a server or client kind and a name are accepted."""
    assert owner.post(keys_path, json=body).status_code == HTTPStatus.UNPROCESSABLE_ENTITY


def test_a_malformed_key_id_is_refused(owner: TestClient, keys_path: str) -> None:
    """A key id outside the id pattern never reaches storage."""
    assert owner.post(f"{keys_path}/not-an-id/revoke").status_code == HTTPStatus.UNPROCESSABLE_ENTITY


def test_non_sdk_and_unknown_keys_do_not_resolve(tenancy: Tenancy, application: FastAPI, org: OrgId) -> None:
    """A malformed value, an unknown key and an API key that is not an SDK key all resolve to nothing."""
    user_key = mint(user_id=OWNER, tenant_id=org, scopes=("data:read",), store=tenancy.sdk_keys)
    unbound = mint(user_id=OWNER, tenant_id=org, scopes=(), kind="server", store=tenancy.sdk_keys)

    assert _resolve(application, "not-a-key") is None
    assert _resolve(application, user_key.plaintext[:-4] + "AAAA") is None
    assert _resolve(application, user_key.plaintext) is None
    assert _resolve(application, unbound.plaintext) is None


def test_an_sdk_key_cannot_call_the_management_api(application: FastAPI, owner: TestClient, keys_path: str) -> None:
    """SDK keys only read config: presented to a management route, even a read, they are refused."""
    secret = owner.post(keys_path, json={"kind": "server", "name": "Backend"}).json()["secret"]
    application.dependency_overrides.clear()

    with TestClient(application) as sdk:
        listed = sdk.get(keys_path, headers={"Authorization": f"Bearer {secret}"})
        written = sdk.post(
            keys_path, json={"kind": "server", "name": "X"}, headers={"Authorization": f"Bearer {secret}"}
        )

    assert listed.status_code == HTTPStatus.UNAUTHORIZED
    assert written.status_code == HTTPStatus.UNAUTHORIZED


def test_the_sdk_keys_table_meets_the_api_key_store_contract(tenancy: Tenancy) -> None:
    """The SDK keys table supports everything the shared key store relies on."""
    assert_api_key_store_contract(tenancy.sdk_keys)


def test_the_openapi_document_lists_the_sdk_key_routes(owner: TestClient) -> None:
    """The OpenAPI document lists the SDK key routes."""
    paths = owner.get("/openapi.json").json()["paths"]
    base = "/v1/orgs/{org_id}/projects/{project_key}/environments/{environment_key}/sdk-keys"

    assert {base, base + "/{key_id}/revoke"} <= set(paths)
