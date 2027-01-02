"""Fixtures every console journey shares: a throwaway org to act in and a fresh browser page.

The page's context records no trace, which would carry the session and the staging gate cookies
into a public artifact. A failed journey leaves one screenshot instead, with the sign-in fields
and any new SDK key masked, in the run's browser artifacts directory, which the shared workflow
uploads from a staging run.
"""

import secrets
from collections.abc import Iterator
from dataclasses import dataclass
from http import HTTPStatus
from pathlib import Path
from typing import Final

import pytest
from playwright.sync_api import Browser, Page, ViewportSize
from webbpulse.e2e import Credentials, E2EEnvironment, LoginForm
from webbpulse.e2e.browser import GUARD_ATTRIBUTE, ReadOnlyRouteGuard
from webbpulse.e2e.client import E2EClient
from webbpulse.e2e.gate import GateCookies
from webbpulse.e2e.identity import login

from e2e.console.failure_capture import capture_page, should_capture
from e2e.console.sign_in_page import SignInPage
from e2e.isolation_cases import create_org, org_slug, seed_org

VIEWPORT: Final[ViewportSize] = {"width": 1440, "height": 900}
"""The desktop viewport every journey opens in."""


@dataclass(frozen=True)
class ConsoleProject:
    """The throwaway org's project a journey works in.

    Attributes:
        org_id: The org's id.
        project_key: The project's key.
        environment_key: The key of the project's one environment.
        environment_name: That environment's display name, which labels its switches.
        flag_key: The key of the project's seeded boolean flag, off until a journey switches it on.
        production: Whether the console treats the environment as production and confirms its switches.
    """

    org_id: str
    project_key: str
    environment_key: str
    environment_name: str
    flag_key: str
    production: bool


@pytest.fixture(scope="module")
def console_api(anon: E2EClient, credentials: Credentials) -> E2EClient:
    """An API client signed in as the run's user, for seeding and for reading back what the console did.

    Args:
        anon: The anonymous client, which the login signs in.
        credentials: The run's user.

    Returns:
        The signed-in client.
    """
    return login(anon, credentials.email, credentials.password).client


@pytest.fixture(scope="module")
def console_project(
    request: pytest.FixtureRequest, e2e_env: E2EEnvironment, console_api: E2EClient
) -> Iterator[ConsoleProject]:
    """An org of the run's user holding one project and one environment, deleted with everything in it.

    Args:
        request: The pytest request, for teardown warnings.
        e2e_env: The run's environment.
        console_api: The signed-in API client.

    Yields:
        The project.
    """
    org = create_org(console_api, org_slug(e2e_env.run_id, "console"))
    try:
        tag = secrets.token_hex(4)
        seeded = seed_org(console_api, org.org_id, suffix=tag)
        yield ConsoleProject(
            org_id=org.org_id,
            project_key=seeded.params["project_key"],
            environment_key=seeded.params["environment_key"],
            environment_name=f"Prod {tag}",
            flag_key=seeded.params["flag_key"],
            production=True,
        )
    finally:
        response = console_api.request("DELETE", f"/v1/orgs/{org.org_id}")
        if response.status_code not in {HTTPStatus.OK, HTTPStatus.NOT_FOUND}:
            request.config.issue_config_time_warning(
                UserWarning(f"Deleting console org {org.org_id} answered {response.status_code}."),
                stacklevel=2,
            )


@pytest.fixture
def console_page(  # noqa: PLR0913, PLR0917
    request: pytest.FixtureRequest,
    browser: Browser,
    e2e_env: E2EEnvironment,
    gate_cookies: GateCookies | None,
    login_form: LoginForm,
    browser_artifacts_dir: Path,
) -> Iterator[Page]:
    """A page in a fresh, signed-out browser context, captured in a screenshot when its test fails.

    On a read-only run that signs in, the page's requests to the API pass through the shared guard,
    which lets it sign in and read but never write.

    Args:
        request: The pytest request, whose node carries the outcome the shared plugin records.
        browser: The run's browser.
        e2e_env: The run's environment.
        gate_cookies: The staging web gate cookies, or None where there is no gate.
        login_form: The console's login form, whose fields a screenshot masks.
        browser_artifacts_dir: The run's directory for browser artifacts.

    Yields:
        The page.
    """
    context = browser.new_context(base_url=e2e_env.web_base_url, viewport=VIEWPORT)
    context.set_default_timeout(e2e_env.browser_timeout_ms)
    if gate_cookies is not None:
        context.add_cookies(gate_cookies.as_playwright_cookies())  # pyright: ignore[reportArgumentType]
    if e2e_env.signs_in_read_only:
        guard = ReadOnlyRouteGuard.for_api(e2e_env.api_base_url, e2e_env.web_base_url)
        context.route(guard.matches, guard)
        setattr(context, GUARD_ATTRIBUTE, guard)
    page = context.new_page()
    try:
        yield page
        failed = bool(getattr(request.node, "_webbpulse_e2e_failed", False))
        if should_capture(e2e_env, failed=failed):
            capture_page(page, login_form, browser_artifacts_dir, request.node.nodeid)
    finally:
        context.close()


@pytest.fixture
def sign_in_page(
    console_page: Page, login_form: LoginForm, e2e_env: E2EEnvironment, credentials: Credentials
) -> SignInPage:
    """The sign-in page object for a fresh page, set to sign in as the run's user.

    Args:
        console_page: The fresh page.
        login_form: The console's login form.
        e2e_env: The run's environment.
        credentials: The run's user.

    Returns:
        The page object, not yet opened.
    """
    return SignInPage(console_page, login_form, e2e_env, credentials)
