"""Shared fixtures: moto-backed tables, a seeded org directory and an authenticated test client."""

import asyncio
from collections.abc import Callable, Iterator
from dataclasses import dataclass

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from webbpulse.dynamodb import Repository
from webbpulse.identity import create_identity_tables
from webbpulse.identity.api_keys import API_KEY_TABLE, DynamoApiKeyStore
from webbpulse.identity.claims import AuthorizerClaims
from webbpulse.ratelimit import RATE_LIMIT_TABLE
from webbpulse.tenancy.core import OrgId, OrgRole
from webbpulse.tenancy.store import DynamoOrgDirectory, OrgScopedRepository
from webbpulse.testing import create_table

from app.config import get_settings
from app.main import create_app
from app.routes import caller_claims
from app.store import FlagStore

FLAGS_TABLE = "flagvane-test-flags"
DIRECTORY_TABLE = "flagvane-test-directory"
SDK_KEYS_TABLE = "flagvane-test-sdk-keys"
RATE_LIMITS_TABLE = "flagvane-test-rate-limits"
OWNER = "user-owner"
OUTSIDER = "user-outsider"
IDENTITY_PREFIX = "flagvane-test"
ISSUER = "http://testserver/api/auth"
SIGNING_KEY = "arn:aws:kms:us-west-2:111122223333:key/aaaaaaaa-1111-1111-1111-aaaaaaaaaaaa"
EMAIL_REQUEST_FLOOR = "IDENTITY_EMAIL_REQUEST_MIN_SECONDS"


@pytest.fixture(autouse=True)
def _no_email_request_floor(monkeypatch: pytest.MonkeyPatch) -> None:
    """Drop the least time a resend or password-reset request takes, so no test sleeps it out.

    Args:
        monkeypatch: Sets the issuer's floor to zero.
    """
    monkeypatch.setenv(EMAIL_REQUEST_FLOOR, "0")


@dataclass(frozen=True, slots=True)
class Tenancy:
    """The tables and stores a test runs against.

    Attributes:
        flags: The repository over the flags table.
        directory: The org directory.
        store: The flag store over the flags table.
        sdk_keys: The SDK key store over the SDK keys table.
    """

    flags: Repository
    directory: DynamoOrgDirectory
    store: FlagStore
    sdk_keys: DynamoApiKeyStore

    def create_org(self, slug: str, owner: str = OWNER) -> OrgId:
        """Create an org owned by a user.

        Args:
            slug: The org's slug.
            owner: The owning user's id.

        Returns:
            The new org's id.
        """
        org = asyncio.run(self.directory.create_org(slug=slug, name=slug.title(), owner_user_id=owner))
        return org.org_id

    def add_member(self, org_id: OrgId, user_id: str, role: OrgRole) -> None:
        """Add a user to an org with a role.

        Args:
            org_id: The org.
            user_id: The user.
            role: The role.
        """
        asyncio.run(self.directory.set_role(org_id, user_id, role))


@pytest.fixture
def tenancy(monkeypatch: pytest.MonkeyPatch, dynamodb_resource: object) -> Iterator[Tenancy]:
    """Moto-backed flags, directory and SDK keys tables with the stores over them.

    Args:
        monkeypatch: Points the settings at the test tables.
        dynamodb_resource: The moto DynamoDB resource.

    Yields:
        The tables and stores.
    """
    monkeypatch.setenv("ENVIRONMENT", "test")
    monkeypatch.setenv("FLAGS_TABLE", FLAGS_TABLE)
    monkeypatch.setenv("DIRECTORY_TABLE", DIRECTORY_TABLE)
    monkeypatch.setenv("SDK_KEYS_TABLE", SDK_KEYS_TABLE)
    monkeypatch.setenv("RATE_LIMITS_TABLE", RATE_LIMITS_TABLE)
    get_settings.cache_clear()
    create_table(dynamodb_resource, FLAGS_TABLE, range_key="sk")
    create_table(dynamodb_resource, DIRECTORY_TABLE, range_key="sk", ttl_attribute="expires_at")
    create_table(dynamodb_resource, SDK_KEYS_TABLE, request=API_KEY_TABLE.create_table_request())
    create_table(dynamodb_resource, RATE_LIMITS_TABLE, ttl_attribute="expires_at")
    flags = Repository(FLAGS_TABLE)
    directory = DynamoOrgDirectory(Repository(DIRECTORY_TABLE), flags)
    yield Tenancy(
        flags=flags,
        directory=directory,
        store=FlagStore(OrgScopedRepository(flags)),
        sdk_keys=DynamoApiKeyStore(Repository(SDK_KEYS_TABLE)),
    )
    get_settings.cache_clear()


@pytest.fixture
def application(tenancy: Tenancy) -> FastAPI:
    """The application over the test tables.

    Args:
        tenancy: The test tables and stores.

    Returns:
        The application.
    """
    return create_app(store=tenancy.store, directory=tenancy.directory, sdk_keys=tenancy.sdk_keys)


TEST_USER_HEADER = "x-test-user"


def _test_claims(request: Request) -> AuthorizerClaims:
    """Stand in for the authorizer: the caller is whoever the test header names.

    Args:
        request: The incoming request.

    Returns:
        Claims naming that user.
    """
    return AuthorizerClaims({"sub": request.headers[TEST_USER_HEADER]})


@pytest.fixture
def client_for(application: FastAPI) -> Iterator[Callable[[str], TestClient]]:
    """Build test clients whose requests carry a given user's verified claims.

    Args:
        application: The application under test.

    Yields:
        A function from a user id to a client authenticated as that user.
    """
    application.dependency_overrides[caller_claims] = _test_claims
    clients: list[TestClient] = []

    def build(user_id: str) -> TestClient:
        """Build a client authenticated as one user.

        Args:
            user_id: The user the claims name.

        Returns:
            The client.
        """
        client = TestClient(application, headers={TEST_USER_HEADER: user_id})
        clients.append(client)
        return client

    yield build
    application.dependency_overrides.clear()
    for client in clients:
        client.close()


@pytest.fixture
def identity_client(
    monkeypatch: pytest.MonkeyPatch, tenancy: Tenancy, dynamodb_resource: object
) -> Iterator[TestClient]:
    """A client for the application with the identity routes switched on over moto tables.

    Args:
        monkeypatch: Sets the identity environment.
        tenancy: The flags, directory and SDK keys tables.
        dynamodb_resource: The moto DynamoDB resource.

    Yields:
        The client.
    """
    monkeypatch.setenv("IDENTITY_ENABLED", "true")
    monkeypatch.setenv("IDENTITY_TABLE_PREFIX", IDENTITY_PREFIX)
    monkeypatch.setenv("IDENTITY_ENVIRONMENT", "test")
    monkeypatch.setenv("IDENTITY_ISSUER", ISSUER)
    monkeypatch.setenv("IDENTITY_AUDIENCE", "flagvane-test-api")
    monkeypatch.setenv("IDENTITY_SIGNING_KEY_ARNS", f'["{SIGNING_KEY}"]')
    monkeypatch.setenv("IDENTITY_SIGNER", "local")
    monkeypatch.setenv("IDENTITY_PASSWORD_BREACH_CHECK", "false")
    get_settings.cache_clear()
    create_identity_tables(dynamodb_resource.meta.client, IDENTITY_PREFIX)  # type: ignore[attr-defined]
    create_table(dynamodb_resource, RATE_LIMIT_TABLE, ttl_attribute="expires_at")
    application = create_app(store=tenancy.store, directory=tenancy.directory, sdk_keys=tenancy.sdk_keys)
    with TestClient(application, base_url="https://testserver") as client:
        yield client
