"""The console's sign-in: the identity issuer mounted on the Flagvane API behind its switch."""

import base64
from collections.abc import Iterator
from http import HTTPStatus

import pytest
from fastapi.testclient import TestClient
from webbpulse.identity import (
    DeviceGrantStores,
    DynamoUsersRepository,
    InMemoryDeviceCodeStore,
    InMemoryDeviceGrantStore,
    User,
    create_identity_tables,
)

from app.config import Settings, get_settings
from app.identity import build_device_grant_stores
from app.main import create_app
from tests.conftest import Tenancy

IDENTITY_PREFIX = "flagvane-test"
ISSUER = "http://testserver/api/auth"
SIGNING_KEY = "arn:aws:kms:us-west-2:111122223333:key/aaaaaaaa-1111-1111-1111-aaaaaaaaaaaa"
EMAIL = "owner@example.com"
PASSWORD = "correct horse battery staple 42"  # noqa: S105
DISCOVERY = "/api/auth/.well-known/openid-configuration"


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
    application = create_app(store=tenancy.store, directory=tenancy.directory, sdk_keys=tenancy.sdk_keys)
    with TestClient(application, base_url="https://testserver") as client:
        yield client


def test_the_identity_routes_are_off_by_default(tenancy: Tenancy) -> None:
    """Without the switch the API serves no sign-in, so it deploys before its tables exist."""
    application = create_app(store=tenancy.store, directory=tenancy.directory, sdk_keys=tenancy.sdk_keys)
    with TestClient(application) as client:
        assert client.get(DISCOVERY).status_code == HTTPStatus.NOT_FOUND


def test_the_issuer_publishes_its_discovery_document(identity_client: TestClient) -> None:
    """The gateway's JWT authorizer reads the issuer from discovery, byte for byte."""
    response = identity_client.get(DISCOVERY)
    assert response.status_code == HTTPStatus.OK
    assert response.json()["issuer"] == ISSUER


def test_a_verified_user_signs_in_and_refreshes_with_the_cookie(identity_client: TestClient) -> None:
    """Registration waits on the address; once verified, sign-in sets the refresh cookie the console spends."""
    registered = identity_client.post("/api/auth/register", json={"email": EMAIL, "password": PASSWORD})
    assert registered.status_code == HTTPStatus.FORBIDDEN
    assert registered.json()["error_code"] == "EMAIL_VERIFICATION_REQUIRED"
    users: DynamoUsersRepository[User] = DynamoUsersRepository(prefix=IDENTITY_PREFIX)
    user = users.get_by_email(EMAIL)
    assert user is not None
    users.update(user.id, email_verified=True)

    login = identity_client.post("/api/auth/login", json={"email": EMAIL, "password": PASSWORD})
    assert login.status_code == HTTPStatus.OK, login.text
    assert login.json()["access_token"]

    refreshed = identity_client.post("/api/auth/refresh")
    assert refreshed.status_code == HTTPStatus.OK, refreshed.text
    assert refreshed.json()["access_token"]


def test_a_refresh_without_a_cookie_is_refused(identity_client: TestClient) -> None:
    """A first-time visitor has no session to refresh."""
    assert identity_client.post("/api/auth/refresh").status_code == HTTPStatus.UNAUTHORIZED


DEVICE_CLIENT_ID = "flagvane-cli"
DEVICE_MASTER_KEY = base64.b64encode(bytes(range(32))).decode("ascii")


@pytest.fixture
def device_client(monkeypatch: pytest.MonkeyPatch, tenancy: Tenancy, dynamodb_resource: object) -> Iterator[TestClient]:
    """A client for the application with the identity routes and device login switched on.

    Args:
        monkeypatch: Sets the identity and device grant environment.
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
    monkeypatch.setenv("IDENTITY_DEVICE_GRANT_ENABLED", "true")
    monkeypatch.setenv("IDENTITY_DEVICE_CLIENTS", f'{{"{DEVICE_CLIENT_ID}": "Flagvane CLI"}}')
    monkeypatch.setenv("IDENTITY_DEVICE_SCOPES_SUPPORTED", '["data:read", "data:write"]')
    monkeypatch.setenv("IDENTITY_TOTP_MASTER_KEY", DEVICE_MASTER_KEY)
    get_settings.cache_clear()
    create_identity_tables(dynamodb_resource.meta.client, IDENTITY_PREFIX)  # type: ignore[attr-defined]
    stores = DeviceGrantStores(codes=InMemoryDeviceCodeStore(), grants=InMemoryDeviceGrantStore())
    application = create_app(
        store=tenancy.store, directory=tenancy.directory, sdk_keys=tenancy.sdk_keys, device_grant_stores=stores
    )
    with TestClient(application, base_url="https://testserver") as client:
        yield client


def test_the_device_routes_are_off_by_default(identity_client: TestClient) -> None:
    """Without the device switch the issuer opens no device code endpoint."""
    response = identity_client.post("/api/auth/device/code", data={"client_id": DEVICE_CLIENT_ID})

    assert response.status_code == HTTPStatus.NOT_FOUND


def test_the_cli_starts_a_device_login(device_client: TestClient) -> None:
    """``flagvane login`` gets a device code and a user code to show the person."""
    response = device_client.post("/api/auth/device/code", data={"client_id": DEVICE_CLIENT_ID})

    assert response.status_code == HTTPStatus.OK, response.text
    body = response.json()
    assert body["device_code"]
    assert body["user_code"]
    assert body["verification_uri"].startswith(f"{ISSUER}/device")


def test_an_unknown_client_cannot_start_a_device_login(device_client: TestClient) -> None:
    """Only the Flagvane CLI's client id may start a device login."""
    response = device_client.post("/api/auth/device/code", data={"client_id": "someone-else"})

    assert response.status_code == HTTPStatus.UNAUTHORIZED
    assert response.json()["error"] == "invalid_client"


def test_device_login_reads_its_stores_from_the_identity_tables(monkeypatch: pytest.MonkeyPatch) -> None:
    """With identity and device login on, the stores default to the identity tables; otherwise none."""
    monkeypatch.setenv("IDENTITY_ENABLED", "true")
    monkeypatch.setenv("IDENTITY_TABLE_PREFIX", IDENTITY_PREFIX)
    monkeypatch.setenv("IDENTITY_DEVICE_GRANT_ENABLED", "false")
    assert build_device_grant_stores(Settings()) is None

    monkeypatch.setenv("IDENTITY_DEVICE_GRANT_ENABLED", "true")
    assert build_device_grant_stores(Settings()) is not None
