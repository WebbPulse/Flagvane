"""Tests for per-route CORS: SDK routes answer browsers on any origin, the management API only the console."""

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from http import HTTPStatus
from typing import Final

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from webbpulse.tenancy.core import OrgId
from webbpulse.tenancy.store import OrgScopedRepository

from app.config import get_settings
from app.main import create_app
from app.publisher import SnapshotObject, SnapshotPublisher
from app.sdk_routes import SNAPSHOT_URL_HEADER
from app.store import FlagStore
from tests.conftest import OWNER, Tenancy

CONSOLE: Final = "https://console.flagvane.test"
CUSTOMER: Final = "https://shop.example.com"
CDN: Final = "https://d111111abcdef8.cloudfront.net"
CONFIG: Final = "/v1/config"
ALLOW_ORIGIN: Final = "access-control-allow-origin"
ALLOW_CREDENTIALS: Final = "access-control-allow-credentials"


class DiscardingWriter:
    """A snapshot writer that keeps nothing, so publishing is on without a bucket."""

    async def put(self, snapshot_object: SnapshotObject) -> None:
        """Accept one snapshot object and drop it.

        Args:
            snapshot_object: The object.
        """
        assert snapshot_object.key

    async def delete(self, key: str) -> None:
        """Accept one deletion and ignore it.

        Args:
            key: The object key.
        """
        assert key


@dataclass(frozen=True, slots=True)
class Environment:
    """An environment with a client SDK key.

    Attributes:
        org: The org holding it.
        path: The project's management API path.
        client_key: A client SDK key's secret for the environment.
    """

    org: OrgId
    path: str
    client_key: str


@pytest.fixture
def application(tenancy: Tenancy, monkeypatch: pytest.MonkeyPatch) -> FastAPI:
    """The application as a deployed stack builds it: the console's origin and a snapshot CDN.

    Args:
        tenancy: The test tables and stores.
        monkeypatch: Sets the console origin and CDN URL.

    Returns:
        The application.
    """
    monkeypatch.setenv("CORS_ALLOW_ORIGINS", CONSOLE)
    monkeypatch.setenv("SNAPSHOT_CDN_URL", CDN)
    get_settings.cache_clear()
    store = FlagStore(OrgScopedRepository(tenancy.flags), publisher=SnapshotPublisher(DiscardingWriter()))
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
def environment(tenancy: Tenancy, owner: TestClient) -> Environment:
    """A project ``web`` with a ``production`` environment and a client key for it.

    Args:
        tenancy: The test tables and stores.
        owner: A client authenticated as the org owner.

    Returns:
        The environment.
    """
    org = tenancy.create_org("acme")
    path = f"/v1/orgs/{org}/projects/web"
    assert owner.post(f"/v1/orgs/{org}/projects", json={"key": "web", "name": "Web"}).status_code == (
        HTTPStatus.CREATED
    )
    created = owner.post(f"{path}/environments", json={"key": "production", "name": "Production"})
    assert created.status_code == HTTPStatus.CREATED
    minted = owner.post(f"{path}/environments/production/sdk-keys", json={"kind": "client", "name": "Browser"})
    assert minted.status_code == HTTPStatus.CREATED
    secret: str = minted.json()["secret"]
    return Environment(org=org, path=path, client_key=secret)


@pytest.fixture
def browser(application: FastAPI) -> Iterator[TestClient]:
    """A client carrying no user session, as a browser SDK calls the API.

    Args:
        application: The application under test.

    Yields:
        The client.
    """
    with TestClient(application) as client:
        yield client


def _listed(value: str | None) -> set[str]:
    """The lowercased names in a comma-separated CORS header.

    Args:
        value: The header, or ``None`` when absent.

    Returns:
        The names.
    """
    return {name.strip().lower() for name in (value or "").split(",") if name.strip()}


@pytest.mark.parametrize("origin", [CUSTOMER, CONSOLE])
def test_a_browser_sdk_on_any_origin_reads_the_snapshot_url_and_etag(
    environment: Environment, browser: TestClient, origin: str
) -> None:
    """A client key's config read from any page exposes the headers that move the SDK to the CDN."""
    response = browser.get(CONFIG, headers={"Origin": origin, "Authorization": f"Bearer {environment.client_key}"})

    assert response.status_code == HTTPStatus.OK
    assert response.headers[ALLOW_ORIGIN] == "*"
    assert ALLOW_CREDENTIALS not in response.headers
    assert {"etag", SNAPSHOT_URL_HEADER.lower()} <= _listed(response.headers.get("access-control-expose-headers"))
    assert response.headers["ETag"]
    assert response.headers[SNAPSHOT_URL_HEADER].startswith(f"{CDN}/")


@pytest.mark.parametrize(
    ("path", "method", "headers"),
    [
        (CONFIG, "GET", "authorization, if-none-match"),
        ("/v1/evaluate", "POST", "authorization, content-type"),
    ],
)
def test_a_preflight_for_an_sdk_route_from_any_origin_is_allowed_without_credentials(
    browser: TestClient, path: str, method: str, headers: str
) -> None:
    """The SDK routes answer a customer page's preflight for the headers an SDK sends."""
    response = browser.options(
        path,
        headers={
            "Origin": CUSTOMER,
            "Access-Control-Request-Method": method,
            "Access-Control-Request-Headers": headers,
        },
    )

    assert response.status_code == HTTPStatus.OK
    assert response.headers[ALLOW_ORIGIN] == "*"
    assert ALLOW_CREDENTIALS not in response.headers
    assert _listed(headers) <= _listed(response.headers.get("access-control-allow-headers"))


def test_a_preflight_for_a_console_route_from_another_origin_is_refused(
    environment: Environment, browser: TestClient
) -> None:
    """The management API refuses a preflight from any page but the console."""
    response = browser.options(
        environment.path,
        headers={
            "Origin": CUSTOMER,
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "authorization",
        },
    )

    assert response.status_code == HTTPStatus.BAD_REQUEST
    assert ALLOW_ORIGIN not in response.headers


def test_a_preflight_for_a_console_route_from_the_console_is_allowed_with_credentials(
    environment: Environment, browser: TestClient
) -> None:
    """The console's own origin keeps its credentialed access to the management API."""
    response = browser.options(
        environment.path,
        headers={
            "Origin": CONSOLE,
            "Access-Control-Request-Method": "PUT",
            "Access-Control-Request-Headers": "authorization, content-type",
        },
    )

    assert response.status_code == HTTPStatus.OK
    assert response.headers[ALLOW_ORIGIN] == CONSOLE
    assert response.headers[ALLOW_CREDENTIALS] == "true"


@pytest.mark.parametrize(("origin", "allowed"), [(CONSOLE, CONSOLE), (CUSTOMER, None)])
def test_a_console_route_names_only_the_console_origin(
    environment: Environment, owner: TestClient, origin: str, allowed: str | None
) -> None:
    """A management response lets the console read it and no other page."""
    response = owner.get(environment.path, headers={"Origin": origin})

    assert response.status_code == HTTPStatus.OK
    assert response.headers.get(ALLOW_ORIGIN) == allowed
