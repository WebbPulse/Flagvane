"""The console's sign-in: the identity issuer mounted on the Flagvane API behind its switch."""

import base64
import json
import re
from collections.abc import Iterator
from http import HTTPStatus
from urllib.parse import parse_qs, urlsplit

import boto3
import pytest
from fastapi.testclient import TestClient
from httpx import Response
from webbpulse.identity import (
    DeviceGrantStores,
    DynamoUsersRepository,
    IdentitySettings,
    InMemoryDeviceCodeStore,
    InMemoryDeviceGrantStore,
    User,
    create_identity_tables,
)
from webbpulse.identity.email import EmailMessage, RecordingEmailSender
from webbpulse.ratelimit import RATE_LIMIT_TABLE
from webbpulse.testing import create_table

from app.config import Settings, get_settings
from app.identity import build_device_grant_stores, build_identity_email_sender, build_identity_settings
from app.main import create_app
from tests.conftest import EMAIL_REQUEST_FLOOR, IDENTITY_PREFIX, ISSUER, SIGNING_KEY, Tenancy

EMAIL = "owner@example.com"
PASSWORD = "correct horse battery staple 42"  # noqa: S105
DISCOVERY = "/api/auth/.well-known/openid-configuration"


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


CONSOLE = "https://flagvane.test"
MAIL_FROM = "no-reply@flagvane.test"
CONFIGURATION_SET = "flagvane-test-transactional"
VERIFY_CONFIRM = "/api/auth/verify-email/confirm"


def _link_in(text: str) -> str:
    """Find the console link in a message's plain text.

    Args:
        text: The plain text part.

    Returns:
        The first link to the console that carries a token.
    """
    return next(word for word in text.split() if word.startswith(CONSOLE) and "token=" in word)


def test_sign_up_mails_a_verification_link_that_verifies_the_address(
    identity_client: TestClient, monkeypatch: pytest.MonkeyPatch, tenancy: Tenancy
) -> None:
    """Sign-up mails a console link whose token verifies the address, after which sign-in works."""
    assert identity_client.post(VERIFY_CONFIRM, json={"token": "x"}).status_code == HTTPStatus.NOT_FOUND
    monkeypatch.setenv("IDENTITY_FRONTEND_BASE_URL", CONSOLE)
    get_settings.cache_clear()
    sender = RecordingEmailSender()
    application = create_app(
        store=tenancy.store, directory=tenancy.directory, sdk_keys=tenancy.sdk_keys, email_sender=sender
    )
    with TestClient(application, base_url="https://testserver") as client:
        client.post("/api/auth/register", json={"email": EMAIL, "password": PASSWORD})

        message = sender.last_for(EMAIL)
        assert message is not None
        assert message.tags["purpose"] == "verify_email"
        link = urlsplit(_link_in(message.text))
        assert link.path == "/verify-email"

        confirmed = client.post(VERIFY_CONFIRM, json={"token": parse_qs(link.query)["token"][0]})
        assert confirmed.status_code == HTTPStatus.OK, confirmed.text
        login = client.post("/api/auth/login", json={"email": EMAIL, "password": PASSWORD})
        assert login.status_code == HTTPStatus.OK, login.text


def test_a_configured_from_address_mounts_the_email_routes(
    identity_client: TestClient, monkeypatch: pytest.MonkeyPatch, tenancy: Tenancy
) -> None:
    """With only ``IDENTITY_EMAIL_FROM`` added, the application builds its own sender."""
    assert identity_client.post(VERIFY_CONFIRM, json={"token": "x"}).status_code == HTTPStatus.NOT_FOUND
    monkeypatch.setenv("IDENTITY_EMAIL_FROM", MAIL_FROM)
    application = create_app(store=tenancy.store, directory=tenancy.directory, sdk_keys=tenancy.sdk_keys)
    with TestClient(application, base_url="https://testserver") as client:
        assert client.post(VERIFY_CONFIRM, json={"token": "x"}).status_code == HTTPStatus.BAD_REQUEST


def _identity_settings(email_from: str) -> IdentitySettings:
    """Build issuer settings with a from address and the test configuration set.

    Args:
        email_from: The from address, or an empty string for none.

    Returns:
        The settings.
    """
    return IdentitySettings(
        environment="test",
        issuer=ISSUER,
        audience="flagvane-test-api",
        signing_key_arns=[SIGNING_KEY],
        email_from=email_from,
        ses_configuration_set=CONFIGURATION_SET,
    )


def test_identity_mail_goes_through_ses_from_the_configured_address(monkeypatch: pytest.MonkeyPatch) -> None:
    """The SES client is built on the first send, which names the from address and configuration set."""
    requests: list[dict[str, object]] = []
    built: list[str] = []

    class FakeSes:
        """An SES v2 client that records each send."""

        def send_email(self, **kwargs: object) -> dict[str, str]:
            """Record one send.

            Args:
                **kwargs: The ``SendEmail`` parameters.

            Returns:
                The response, naming the message.
            """
            requests.append(kwargs)
            return {"MessageId": "message-1"}

    def fake_client(service: str) -> FakeSes:
        """Build the recording client.

        Args:
            service: The AWS service asked for.

        Returns:
            The client.
        """
        built.append(service)
        return FakeSes()

    monkeypatch.setattr(boto3, "client", fake_client)
    sender = build_identity_email_sender(_identity_settings(MAIL_FROM))
    assert sender is not None
    assert built == []

    message = EmailMessage(to=EMAIL, subject="Hello", text="Hello", html="<p>Hello</p>")
    assert sender.send(message) == "message-1"
    sender.send(message)

    assert built == ["sesv2"]
    assert [(sent["FromEmailAddress"], sent["ConfigurationSetName"]) for sent in requests] == [
        (MAIL_FROM, CONFIGURATION_SET),
        (MAIL_FROM, CONFIGURATION_SET),
    ]


def test_no_from_address_means_no_sender() -> None:
    """A local stack without a from address sends no identity mail."""
    assert build_identity_email_sender(_identity_settings("")) is None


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
    create_table(dynamodb_resource, RATE_LIMIT_TABLE, ttl_attribute="expires_at")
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


@pytest.mark.usefixtures("identity_client")
def test_the_email_request_floor_is_off_only_in_unit_tests(monkeypatch: pytest.MonkeyPatch) -> None:
    """Unit tests skip the floor; a deployment, which leaves it unset, keeps at least a second."""
    assert build_identity_settings().email_request_min_seconds == 0

    monkeypatch.delenv(EMAIL_REQUEST_FLOOR)
    assert build_identity_settings().email_request_min_seconds >= 1


CLI_DEVICE_GRANT = "urn:ietf:params:oauth:grant-type:device_code"
SIGNATURE_FIELD = re.compile(r'name="signature" value="([^"]+)"')


def _verified_user_id(email: str = EMAIL) -> str:
    """Verify a registered address and read the account's id from the users table.

    Args:
        email: The registered address.

    Returns:
        The account's id.
    """
    users: DynamoUsersRepository[User] = DynamoUsersRepository(prefix=IDENTITY_PREFIX)
    user = users.get_by_email(email)
    assert user is not None
    users.update(user.id, email_verified=True)
    return user.id


def _claims_in(response: Response) -> dict[str, object]:
    """Read the claims of the access token a sign-in route answered.

    Args:
        response: The route's response.

    Returns:
        The token's claims.
    """
    assert response.status_code == HTTPStatus.OK, response.text
    payload = response.json()["access_token"].split(".")[1]
    claims: dict[str, object] = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    return claims


def _gateway_headers(claims: dict[str, object]) -> dict[str, str]:
    """Carry verified claims as the gateway's JWT authorizer forwards them.

    Args:
        claims: The token's claims.

    Returns:
        The request headers.
    """
    return {"x-amzn-request-context": json.dumps({"authorizer": {"jwt": {"claims": claims}}})}


def test_every_password_session_token_names_its_account(identity_client: TestClient) -> None:
    """Sign-in, refresh and the password step-up each answer a token whose subject is the account."""
    identity_client.post("/api/auth/register", json={"email": EMAIL, "password": PASSWORD})
    user_id = _verified_user_id()

    login = identity_client.post("/api/auth/login", json={"email": EMAIL, "password": PASSWORD})
    refreshed = identity_client.post("/api/auth/refresh")
    stepped_up = identity_client.post(
        "/api/auth/step-up",
        json={"password": PASSWORD},
        headers={"authorization": f"Bearer {refreshed.json()['access_token']}"},
    )

    assert [_claims_in(response)["sub"] for response in (login, refreshed, stepped_up)] == [user_id] * 3


@pytest.mark.usefixtures("identity_client")
def test_sign_up_answers_no_token_until_its_account_is_verified(
    monkeypatch: pytest.MonkeyPatch, tenancy: Tenancy
) -> None:
    """Neither sign-up nor the mailed link starts a session; the sign-in after them names the new account."""
    monkeypatch.setenv("IDENTITY_FRONTEND_BASE_URL", CONSOLE)
    get_settings.cache_clear()
    sender = RecordingEmailSender()
    application = create_app(
        store=tenancy.store, directory=tenancy.directory, sdk_keys=tenancy.sdk_keys, email_sender=sender
    )
    with TestClient(application, base_url="https://testserver") as client:
        registered = client.post("/api/auth/register", json={"email": EMAIL, "password": PASSWORD})
        message = sender.last_for(EMAIL)
        assert message is not None
        token = parse_qs(urlsplit(_link_in(message.text)).query)["token"][0]
        confirmed = client.post(VERIFY_CONFIRM, json={"token": token})
        login = client.post("/api/auth/login", json={"email": EMAIL, "password": PASSWORD})

    assert registered.status_code == HTTPStatus.FORBIDDEN
    assert "access_token" not in registered.json()
    assert "access_token" not in confirmed.json()
    assert _claims_in(login)["sub"] == _verified_user_id()


def test_a_cli_login_and_its_refresh_name_the_account_that_approved(device_client: TestClient) -> None:
    """The token ``flagvane login`` receives, and each one it refreshes to, names the approving account."""
    device_client.post("/api/auth/register", json={"email": EMAIL, "password": PASSWORD})
    user_id = _verified_user_id()
    login = device_client.post("/api/auth/login", json={"email": EMAIL, "password": PASSWORD})
    person = _gateway_headers(_claims_in(login))
    started = device_client.post("/api/auth/device/code", data={"client_id": DEVICE_CLIENT_ID}).json()

    page = device_client.get("/api/auth/device", params={"user_code": started["user_code"]}, headers=person)
    signature = SIGNATURE_FIELD.search(page.text)
    assert signature is not None, page.text
    approved = device_client.post(
        "/api/auth/device/approve",
        data={"user_code": started["user_code"], "signature": signature[1], "decision": "allow"},
        headers={**person, "origin": ISSUER.removesuffix("/api/auth")},
    )
    assert approved.status_code == HTTPStatus.OK, approved.text
    issued = device_client.post(
        "/api/auth/device/token",
        data={
            "grant_type": CLI_DEVICE_GRANT,
            "client_id": DEVICE_CLIENT_ID,
            "device_code": started["device_code"],
        },
    )
    refreshed = device_client.post(
        "/api/auth/device/token",
        data={
            "grant_type": "refresh_token",
            "client_id": DEVICE_CLIENT_ID,
            "refresh_token": issued.json()["refresh_token"],
        },
    )

    assert [_claims_in(response)["sub"] for response in (issued, refreshed)] == [user_id] * 2
