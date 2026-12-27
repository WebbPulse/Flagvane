"""The e2e tenant path walks cleanly over healthy tables and fails on any misnamed tenant table."""

from collections.abc import Callable, Iterator
from typing import Literal

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from webbpulse.dynamodb import Repository
from webbpulse.identity.api_keys import DynamoApiKeyStore
from webbpulse.identity.claims import AuthorizerClaims
from webbpulse.tenancy.store import DynamoOrgDirectory, OrgScopedRepository

from app.main import create_app
from app.routes import caller_claims
from app.store import FlagStore
from e2e.isolation_cases import SeedingError, create_org
from e2e.tenant_path import (
    TenantPath,
    TenantPathError,
    evaluate_flag,
    find_listed_org,
    read_flag_from_config,
    require_listed_flag,
    seed_tenant_path,
)
from tests.conftest import DIRECTORY_TABLE, FLAGS_TABLE, OWNER, SDK_KEYS_TABLE, Tenancy

type BrokenTable = Literal["flags", "directory", "sdk-keys"]


def _doubled(table: str) -> str:
    """The name a doubled table prefix produces, which names no table.

    Args:
        table: The physical table name.

    Returns:
        The misnamed table.
    """
    return f"flagvane-test-{table}"


def _owner_claims(request: Request) -> AuthorizerClaims:
    """Stand in for the authorizer: every caller is the org owner.

    Args:
        request: The incoming request.

    Returns:
        Claims naming the owner.
    """
    del request
    return AuthorizerClaims({"sub": OWNER})


def _owner_client(application: FastAPI) -> TestClient:
    """A client signed in as the owner that answers server errors as 500s rather than raising them.

    Args:
        application: The application.

    Returns:
        The client.
    """
    application.dependency_overrides[caller_claims] = _owner_claims
    return TestClient(application, raise_server_exceptions=False)


def _walk(client: TestClient) -> TenantPath:
    """Walk the whole staging tenant path as the e2e suite does, reading each answer once.

    Args:
        client: The owner's client.

    Returns:
        The seeded path.
    """
    org = create_org(client, "tenant-path-unit")
    path = seed_tenant_path(client, org.org_id)
    read_flag_from_config(client, path.sdk_key, path.flag_key, attempts=1, pause=0)
    evaluate_flag(client, path.sdk_key, path.flag_key, attempts=1, pause=0)
    find_listed_org(client, org_id=path.org_id)
    require_listed_flag(client, path.org_id, path.project_key, path.flag_key)
    return path


@pytest.fixture
def owner(application: FastAPI) -> Iterator[TestClient]:
    """The owner's client over healthy tables.

    Args:
        application: The application over the test tables.

    Yields:
        The client.
    """
    with _owner_client(application) as client:
        yield client
    application.dependency_overrides.clear()


def test_the_tenant_path_walks_cleanly_over_healthy_tables(owner: TestClient) -> None:
    """Every step answers as a healthy deployment does, and the minted key reads the new flag."""
    path = _walk(owner)

    assert path.sdk_key
    assert repr(path).count(path.sdk_key) == 0


BUILDERS: dict[BrokenTable, Callable[[Tenancy], FastAPI]] = {
    "flags": lambda tenancy: create_app(
        store=FlagStore(OrgScopedRepository(Repository(_doubled(FLAGS_TABLE)))),
        directory=tenancy.directory,
        sdk_keys=tenancy.sdk_keys,
    ),
    "directory": lambda tenancy: create_app(
        store=tenancy.store,
        directory=DynamoOrgDirectory(Repository(_doubled(DIRECTORY_TABLE)), tenancy.flags),
        sdk_keys=tenancy.sdk_keys,
    ),
    "sdk-keys": lambda tenancy: create_app(
        store=tenancy.store,
        directory=tenancy.directory,
        sdk_keys=DynamoApiKeyStore(Repository(_doubled(SDK_KEYS_TABLE))),
    ),
}


@pytest.mark.parametrize("broken", sorted(BUILDERS))
def test_the_tenant_path_fails_on_a_misnamed_tenant_table(tenancy: Tenancy, broken: BrokenTable) -> None:
    """A doubled prefix on any one tenant table fails the walk rather than letting it pass."""
    application = BUILDERS[broken](tenancy)

    with _owner_client(application) as client, pytest.raises(SeedingError, match="answered 500"):
        _walk(client)


def test_a_snapshot_without_the_flag_fails_the_config_read(owner: TestClient) -> None:
    """A key that reads an environment lacking the flag is reported, not passed."""
    path = _walk(owner)

    with pytest.raises(TenantPathError, match="without flag"):
        read_flag_from_config(owner, path.sdk_key, "no-such-flag", attempts=2, pause=0)


def test_an_unknown_sdk_key_fails_the_evaluate(owner: TestClient) -> None:
    """An evaluate refused for its key is reported with the status it answered."""
    path = _walk(owner)

    with pytest.raises(TenantPathError, match="answered 401"):
        evaluate_flag(owner, "fv_not_a_key", path.flag_key, attempts=1, pause=0)


def test_an_org_missing_from_the_list_fails_the_lookup(owner: TestClient) -> None:
    """Looking up a slug the signed-in user does not belong to is reported."""
    _walk(owner)

    with pytest.raises(TenantPathError, match="none of them 'flagvane-e2e-synthetic'"):
        find_listed_org(owner, slug="flagvane-e2e-synthetic")
