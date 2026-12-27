"""Page-load measurements for the signed-in console pages, recorded for the shared page-budget gate.

The run's user signs in through the API, creates a throwaway org holding one project, one
environment and one flag, and then signs in through the real console form once. Each page is
opened cold through the `page_budget` fixture from `webbpulse.e2e.page_budget`, which throttles
the browser to the fixed `slow4g` profile, waits for the page's usable-content marker and
appends one JSON line per load to `PERF_RESULTS_PATH`.

The shared e2e workflow holds the medians to `page-budget.json`. Only `max_ready_ms` and
`max_lcp_ms` can gate, and only once the caller sets `enforce-page-budget` and the file records
a CI baseline; request count and waterfall depth are reported only.
"""

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from http import HTTPStatus
from typing import Final

import pytest
from playwright.sync_api import Browser, BrowserContext, ViewportSize
from webbpulse.e2e import Credentials, E2EEnvironment, LoginForm
from webbpulse.e2e.browser import sign_in
from webbpulse.e2e.client import E2EClient
from webbpulse.e2e.gate import GateCookies
from webbpulse.e2e.identity import login
from webbpulse.e2e.page_budget import PageBudgetHarness

from e2e.isolation_cases import create_org, org_slug, seed_org

pytestmark = pytest.mark.e2e_writes

VIEWPORT: Final[ViewportSize] = {"width": 1440, "height": 900}
"""The desktop viewport every measured page opens in."""


@dataclass(frozen=True)
class ConsoleOrg:
    """The throwaway org the measured pages show.

    Attributes:
        org_id: The org's id.
        org_name: The org's display name, which the org picker lists.
        project_key: The project's key.
        project_name: The project's display name, which the project picker lists.
        flag_key: The flag's key.
        flag_name: The flag's display name, which the flag list shows.
    """

    org_id: str
    org_name: str
    project_key: str
    project_name: str
    flag_key: str
    flag_name: str


@pytest.fixture(scope="module")
def console_org(
    request: pytest.FixtureRequest, e2e_env: E2EEnvironment, anon: E2EClient, credentials: Credentials
) -> Iterator[ConsoleOrg]:
    """An org of the run's user with one project, environment and flag, deleted afterwards.

    Args:
        request: The pytest request, for teardown warnings.
        e2e_env: The run's environment.
        anon: The anonymous client, which the login signs in.
        credentials: The run's user.

    Yields:
        The org.
    """
    client = login(anon, credentials.email, credentials.password).client
    org = create_org(client, org_slug(e2e_env.run_id, "perf"))
    try:
        seeded = seed_org(client, org.org_id)
        yield ConsoleOrg(
            org_id=org.org_id,
            org_name=org.name,
            project_key=seeded.params["project_key"],
            project_name=seeded.project_name,
            flag_key=seeded.params["flag_key"],
            flag_name=seeded.flag_name,
        )
    finally:
        response = client.request("DELETE", f"/v1/orgs/{org.org_id}")
        if response.status_code not in {HTTPStatus.OK, HTTPStatus.NOT_FOUND}:
            request.config.issue_config_time_warning(
                UserWarning(f"Deleting page-load org {org.org_id} answered {response.status_code}."),
                stacklevel=2,
            )


@pytest.fixture(scope="module")
def signed_in_context(
    browser: Browser,
    e2e_env: E2EEnvironment,
    gate_cookies: GateCookies | None,
    login_form: LoginForm,
    credentials: Credentials,
) -> Iterator[BrowserContext]:
    """One browser context signed in through the console form, shared by every page case.

    Signing in once keeps the measured navigations free of the login flow. Each case still
    opens a fresh page with a full navigation, so the console boots with an empty query cache.

    Args:
        browser: The run's browser.
        e2e_env: The run's environment.
        gate_cookies: The staging web gate cookies, or None where there is no gate.
        login_form: The console's login form.
        credentials: The run's user.

    Yields:
        The signed-in context.
    """
    context = browser.new_context(base_url=e2e_env.web_base_url, viewport=VIEWPORT)
    if gate_cookies is not None:
        context.add_cookies(gate_cookies.as_playwright_cookies())  # pyright: ignore[reportArgumentType]
    page = context.new_page()
    sign_in(page, login_form, e2e_env, credentials)
    page.close()
    try:
        yield context
    finally:
        context.close()


@dataclass(frozen=True)
class PageCase:
    """One console page to measure.

    Attributes:
        name: The page's name in the report and in `page-budget.json`.
        path: Builds the route from the org.
        marker: Builds the exact text whose appearance means the page is usable.
    """

    name: str
    path: Callable[[ConsoleOrg], str]
    marker: Callable[[ConsoleOrg], str]


PAGES: Final = (
    PageCase("org_picker", lambda _: "/", lambda org: org.org_name),
    PageCase("project_picker", lambda org: f"/orgs/{org.org_id}", lambda org: org.project_name),
    PageCase(
        "flag_list",
        lambda org: f"/orgs/{org.org_id}/projects/{org.project_key}",
        lambda org: org.flag_name,
    ),
    PageCase(
        "flag_edit",
        lambda org: f"/orgs/{org.org_id}/projects/{org.project_key}/flags/{org.flag_key}",
        lambda _: "Save changes",
    ),
)
"""Every signed-in console page, each named as its entry in `page-budget.json`."""


@pytest.mark.parametrize("case", PAGES, ids=[case.name for case in PAGES])
def test_page_load_is_measured(
    case: PageCase,
    signed_in_context: BrowserContext,
    console_org: ConsoleOrg,
    page_budget: PageBudgetHarness,
) -> None:
    """Each console page reaches usable content, and every cold load of it is recorded.

    Args:
        case: The page to open.
        signed_in_context: The signed-in browser context.
        console_org: The org the page shows.
        page_budget: The shared page-load harness.
    """
    page_budget.record(signed_in_context, case.path(console_org), case.marker(console_org), name=case.name)
