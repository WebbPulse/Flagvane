"""Tests for per-environment SDK keys: minting, listing, revoking and resolving."""

import asyncio
import hashlib
from collections.abc import Callable
from http import HTTPStatus
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from webbpulse.dynamodb import Repository
from webbpulse.identity.api_keys import ApiKeyRecord, DynamoApiKeyStore, mint
from webbpulse.tenancy.core import OrgContext, OrgId
from webbpulse.testing import assert_api_key_store_contract

from app.models import Flag
from app.routes import SDK_KEYS_STATE
from app.sdk_keys import MAX_LIVE_KEYS_PER_ENVIRONMENT, SdkKeyService, SdkPrincipal
from tests.conftest import OUTSIDER, OWNER, SDK_KEYS_TABLE, Tenancy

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


EVALUATE = "/v1/evaluate"


class _LaggingIndexStore(DynamoApiKeyStore):
    """A key store whose tenant index misses a freshly minted key on the first read by id."""

    def __init__(self) -> None:
        """Bind to the test SDK keys table, with the index not yet caught up."""
        super().__init__(Repository(SDK_KEYS_TABLE))
        self.misses = 0

    def get_by_id(self, tenant_id: str, key_id: str) -> ApiKeyRecord | None:
        """Miss the first read, as a GSI that lags the write does, then read the index.

        Args:
            tenant_id: The tenant.
            key_id: The key's id.

        Returns:
            ``None`` the first time, then the record.
        """
        if self.misses == 0:
            self.misses += 1
            return None
        return super().get_by_id(tenant_id, key_id)


def _evaluate(application: FastAPI, secret: str) -> int:
    """Evaluate the seeded ``checkout`` flag with a key and return the status code.

    Args:
        application: The application under test.
        secret: The SDK key.

    Returns:
        The response status code.
    """
    with TestClient(application) as sdk:
        response = sdk.post(
            EVALUATE, json={"flag_key": "checkout", "context": {}}, headers={"Authorization": f"Bearer {secret}"}
        )
    return response.status_code


@pytest.mark.parametrize("archived", ["environments/production", ""])
def test_a_key_is_refused_while_its_environment_or_project_is_archived(
    application: FastAPI, owner: TestClient, org: OrgId, keys_path: str, archived: str
) -> None:
    """Archiving the environment or project refuses its keys at once; restoring brings them back."""
    project = f"/v1/orgs/{org}/projects/web"
    assert owner.post(f"{project}/flags", json=_flag("checkout", client_side=False)).status_code == HTTPStatus.CREATED
    secret = owner.post(keys_path, json={"kind": "server", "name": "Backend"}).json()["secret"]
    target = f"{project}/{archived}".rstrip("/")
    assert _evaluate(application, secret) == HTTPStatus.OK

    assert owner.post(f"{target}/archive", json={"version": 1}).status_code == HTTPStatus.OK
    refused = _evaluate(application, secret)
    assert owner.post(f"{target}/restore", json={"version": 2}).status_code == HTTPStatus.OK

    assert refused == HTTPStatus.UNAUTHORIZED
    assert _evaluate(application, secret) == HTTPStatus.OK


def test_a_key_whose_environment_is_archived_is_not_live(
    tenancy: Tenancy, application: FastAPI, owner: TestClient, org: OrgId, keys_path: str
) -> None:
    """`is_live` refuses a resolved key once its environment is archived."""
    secret = owner.post(keys_path, json={"kind": "server", "name": "Backend"}).json()["secret"]
    project = f"/v1/orgs/{org}/projects/web"
    principal = _resolve(application, secret)
    assert principal is not None
    found = asyncio.run(tenancy.directory.get_org(org))
    assert found is not None
    ctx = OrgContext(org=found, user_id=principal.subject, role="viewer")
    live = asyncio.run(_service(application).is_live(ctx, principal))

    assert owner.post(f"{project}/environments/production/archive", json={"version": 1}).status_code == HTTPStatus.OK

    assert live
    assert not asyncio.run(_service(application).is_live(ctx, principal))


def test_a_key_revokes_immediately_after_minting(
    tenancy: Tenancy, application: FastAPI, owner: TestClient, keys_path: str
) -> None:
    """Revoking a key the tenant index has not caught up with yet still revokes it."""
    lagging = _LaggingIndexStore()
    setattr(application.state, SDK_KEYS_STATE, SdkKeyService(lagging, tenancy.store, index_retry_delay=0))
    minted = owner.post(keys_path, json={"kind": "server", "name": "Backend"}).json()

    revoked = owner.post(f"{keys_path}/{minted['id']}/revoke")

    assert revoked.status_code == HTTPStatus.OK
    assert revoked.json()["revoked_at"] is not None
    assert lagging.misses == 1
    assert _resolve(application, minted["secret"]) is None


def test_keys_are_listed_a_page_at_a_time(owner: TestClient, keys_path: str) -> None:
    """Paging walks the whole oldest-first listing, and the last page carries no cursor."""
    minted = {owner.post(keys_path, json={"kind": "server", "name": f"Key {n}"}).json()["id"] for n in range(3)}
    ids = [key["id"] for key in owner.get(keys_path).json()["items"]]

    first = owner.get(keys_path, params={"limit": 2}).json()
    second = owner.get(keys_path, params={"limit": 2, "cursor": first["cursor"]}).json()

    assert set(ids) == minted
    assert [key["id"] for key in first["items"]] + [key["id"] for key in second["items"]] == ids
    assert first["cursor"] == ids[1]
    assert second["cursor"] is None


@pytest.mark.parametrize(
    ("params", "expected"), [({"cursor": "0" * 32}, 400), ({"cursor": "x"}, 422), ({"limit": 0}, 422)]
)
def test_bad_paging_is_refused(owner: TestClient, keys_path: str, params: Json, expected: int) -> None:
    """A cursor naming no key of the environment is a 400; a malformed cursor or limit a 422."""
    owner.post(keys_path, json={"kind": "server", "name": "Backend"})

    assert owner.get(keys_path, params=params).status_code == expected


def test_minting_past_the_live_key_cap_is_refused(owner: TestClient, keys_path: str) -> None:
    """An environment holds a capped number of unrevoked keys; revoking one frees a slot."""
    ids = [
        owner.post(keys_path, json={"kind": "client", "name": f"Key {n}"}).json()["id"]
        for n in range(MAX_LIVE_KEYS_PER_ENVIRONMENT)
    ]
    staging = keys_path.replace("/production/", "/staging/")

    refused = owner.post(keys_path, json={"kind": "server", "name": "One too many"})
    elsewhere = owner.post(staging, json={"kind": "server", "name": "Other environment"})
    owner.post(f"{keys_path}/{ids[0]}/revoke")
    freed = owner.post(keys_path, json={"kind": "server", "name": "Replacement"})

    assert refused.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    assert elsewhere.status_code == HTTPStatus.CREATED
    assert freed.status_code == HTTPStatus.CREATED
