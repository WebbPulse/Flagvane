"""Anonymous read-only checks of what production serves, for the run that follows each release.

Production has no e2e user, so every signed-in case skips there. These cases need no credential
beyond the deploy role the run already assumes: they send no write that could be accepted, create
nothing and read no tenant data. The two SDK key probes add to the per-address counter that limits
failed keys, which expires by itself.

They run in production only. Staging drives the same routes signed in, behind its access gate.
"""

from http import HTTPStatus
from typing import Any, Final

import httpx
import pytest
from webbpulse.e2e import E2EEnvironment
from webbpulse.e2e.client import E2EClient
from webbpulse.e2e.frontend import cors_preflight, script_sources
from webbpulse.e2e.identity import JWKS_PATH
from webbpulse.e2e.suite import TestFrontend

from e2e.conftest import CONSOLE_LOGIN_FORM
from e2e.deployed_settings import (
    LATEST_VERSION,
    LIVE_ALIAS,
    alias_problems,
    read_deployed_version,
    unthrottled_sdk_routes,
)

__all__ = ["TestFrontend"]

API_FUNCTION: Final = "flagvane-production-api"
SNAPSHOT_CDN_URL: Final = "https://cdn.flagvane.dev"

FOREIGN_ORIGIN: Final = "https://not-flagvane.example"
CLIENT_HEADERS: Final = ("authorization", "content-type")
INVALID_BEARER: Final = {"authorization": "Bearer not-a-credential"}

SIGN_IN_READY_TIMEOUT_MS: Final = 15_000


@pytest.fixture(autouse=True)
def _production_only(e2e_env: E2EEnvironment) -> None:
    """Skip outside production.

    Args:
        e2e_env: The run's environment.
    """
    if not e2e_env.is_production:
        pytest.skip("These cases check production's own hosts and settings; staging runs the signed-in suite.")


def test_health_names_production(anon: E2EClient) -> None:
    """The API behind the production URL is the production Flagvane service.

    Args:
        anon: The anonymous client.
    """
    body = anon.get("/health").json()

    assert body["service"] == "flagvane-api"  # noqa: S101
    assert body["environment"] == "production"  # noqa: S101


def test_console_shell_is_never_cached_and_its_assets_are(http: httpx.Client, e2e_env: E2EEnvironment) -> None:
    """A release reaches returning visitors: the shell revalidates and hashed assets are immutable.

    Args:
        http: The plain HTTP client.
        e2e_env: The run's environment.
    """
    shell = http.get(f"{e2e_env.web_base_url}/")
    sources = script_sources(shell.text)

    assert "no-cache" in shell.headers["cache-control"]  # noqa: S101
    assert sources  # noqa: S101
    for source in sources:
        asset = http.get(str(shell.url.join(source)))
        assert asset.status_code == HTTPStatus.OK  # noqa: S101
        assert "javascript" in asset.headers["content-type"]  # noqa: S101
        assert "immutable" in asset.headers["cache-control"]  # noqa: S101


def test_console_carries_its_security_headers(http: httpx.Client, e2e_env: E2EEnvironment) -> None:
    """The console is served with an enforced CSP, HSTS and framing refused.

    Args:
        http: The plain HTTP client.
        e2e_env: The run's environment.
    """
    headers = http.get(f"{e2e_env.web_base_url}/").headers

    assert "script-src 'self';" in headers["content-security-policy"]  # noqa: S101
    assert "frame-ancestors 'none'" in headers["content-security-policy"]  # noqa: S101
    assert "max-age=" in headers["strict-transport-security"]  # noqa: S101
    assert headers["x-content-type-options"] == "nosniff"  # noqa: S101


def test_sign_in_page_renders_without_errors(page: Any, console_errors: Any, failed_requests: Any) -> None:  # noqa: ANN401
    """A visitor's browser paints the sign-in form, with no script error and no failed API call.

    Args:
        page: The browser page.
        console_errors: The errors the page logged.
        failed_requests: The API calls that failed.
    """
    console_errors.ignore_guard_statuses = True
    failed_requests.ignore_guard_statuses = True

    page.goto(CONSOLE_LOGIN_FORM.path, wait_until="domcontentloaded")
    page.locator(CONSOLE_LOGIN_FORM.password).wait_for(state="visible", timeout=SIGN_IN_READY_TIMEOUT_MS)

    assert not console_errors, console_errors.summary()  # noqa: S101
    assert not failed_requests, failed_requests.summary()  # noqa: S101


def test_management_cors_admits_only_the_console(http: httpx.Client, e2e_env: E2EEnvironment) -> None:
    """The console may call the management API with credentials, and another site may not.

    Args:
        http: The plain HTTP client.
        e2e_env: The run's environment.
    """
    console = cors_preflight(
        http, e2e_env.api_base_url, "/v1/orgs", origin=e2e_env.web_base_url, request_headers=CLIENT_HEADERS
    )
    foreign = cors_preflight(
        http, e2e_env.api_base_url, "/v1/orgs", origin=FOREIGN_ORIGIN, request_headers=CLIENT_HEADERS
    )

    assert console.status_code == HTTPStatus.OK  # noqa: S101
    assert console.headers["access-control-allow-origin"] == e2e_env.web_base_url  # noqa: S101
    assert console.headers["access-control-allow-credentials"] == "true"  # noqa: S101
    assert "access-control-allow-origin" not in foreign.headers  # noqa: S101


@pytest.mark.parametrize(("method", "path"), [("GET", "/v1/config"), ("POST", "/v1/evaluate")])
def test_sdk_cors_admits_any_site_without_credentials(
    http: httpx.Client, e2e_env: E2EEnvironment, method: str, path: str
) -> None:
    """A customer's own site may call the SDK routes, and never with cookies.

    Args:
        http: The plain HTTP client.
        e2e_env: The run's environment.
        method: The route's method.
        path: The route's path.
    """
    response = cors_preflight(
        http, e2e_env.api_base_url, path, origin=FOREIGN_ORIGIN, method=method, request_headers=CLIENT_HEADERS
    )

    assert response.status_code == HTTPStatus.OK  # noqa: S101
    assert response.headers["access-control-allow-origin"] == "*"  # noqa: S101
    assert "access-control-allow-credentials" not in response.headers  # noqa: S101


@pytest.mark.parametrize("headers", [{}, INVALID_BEARER], ids=["no-token", "malformed-token"])
def test_management_api_refuses_a_bad_token(anon: E2EClient, headers: dict[str, str]) -> None:
    """The org list answers 401, not data and not a server error, without a valid token.

    Args:
        anon: The anonymous client.
        headers: The request headers.
    """
    assert anon.get("/v1/orgs", headers=headers).status_code == HTTPStatus.UNAUTHORIZED  # noqa: S101


@pytest.mark.parametrize(("method", "path"), [("GET", "/v1/config"), ("POST", "/v1/evaluate")])
def test_sdk_routes_refuse_an_unknown_key(anon: E2EClient, method: str, path: str) -> None:
    """The app itself refuses an unknown SDK key, which proves the route reaches it.

    Args:
        anon: The anonymous client.
        method: The route's method.
        path: The route's path.
    """
    response = anon.request(method, path, json={} if method == "POST" else None, headers=INVALID_BEARER)

    assert response.status_code == HTTPStatus.UNAUTHORIZED  # noqa: S101
    assert response.json()["error_code"] == "unauthenticated"  # noqa: S101


def test_signing_keys_are_published(anon: E2EClient) -> None:
    """The key set the gateway verifies tokens against is served, so a valid token can pass.

    Args:
        anon: The anonymous client.
    """
    response = anon.get(JWKS_PATH)

    assert response.status_code == HTTPStatus.OK  # noqa: S101
    assert response.json()["keys"]  # noqa: S101


@pytest.mark.parametrize("path", ["/", "/e2e-no-such-snapshot.json"], ids=["listing", "unknown-object"])
def test_snapshot_cdn_serves_nothing_it_was_not_asked_to(http: httpx.Client, path: str) -> None:
    """The CDN refuses a listing and an unknown object, and a browser on any site may read the answer.

    Args:
        http: The plain HTTP client.
        path: The path asked for.
    """
    response = http.get(f"{SNAPSHOT_CDN_URL}{path}", headers={"origin": FOREIGN_ORIGIN})

    assert response.status_code in {HTTPStatus.FORBIDDEN, HTTPStatus.NOT_FOUND}  # noqa: S101
    assert response.headers["access-control-allow-origin"] == "*"  # noqa: S101
    assert response.headers["x-content-type-options"] == "nosniff"  # noqa: S101


def test_live_alias_serves_the_last_deploy(boto3_session: Any) -> None:  # noqa: ANN401
    """The API serves the last deployed code and settings, rate limited and unable to mint users.

    Args:
        boto3_session: The run's AWS session.
    """
    client = boto3_session.client("lambda")

    problems = alias_problems(
        read_deployed_version(client, API_FUNCTION, LIVE_ALIAS),
        read_deployed_version(client, API_FUNCTION, LATEST_VERSION),
    )

    assert not problems, " ".join(problems)  # noqa: S101


def test_sdk_routes_are_throttled_at_the_gateway(boto3_session: Any, e2e_env: E2EEnvironment) -> None:  # noqa: ANN401
    """Both public SDK routes carry their own gateway throttle.

    Args:
        boto3_session: The run's AWS session.
        e2e_env: The run's environment.
    """
    assert unthrottled_sdk_routes(boto3_session.client("apigatewayv2"), e2e_env.api_id) == ()  # noqa: S101
