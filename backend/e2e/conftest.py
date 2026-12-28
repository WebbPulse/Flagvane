"""Load the shared `webbpulse.e2e` plugin and its page-load harness, and say how the console signs in."""

from pathlib import Path

import pytest
from webbpulse.e2e import E2EEnvironment, LoginForm

pytest_plugins = ["webbpulse.e2e", "webbpulse.e2e.page_budget"]

CONSOLE_LOGIN_FORM = LoginForm(
    path="/login",
    email="input[name=email]",
    password="input[name=password]",  # noqa: S106
    submit="form:has(input[name=password]) button[type=submit]",
    signed_in_marker="header button:has-text('Sign out')",
    sign_out="header button:has-text('Sign out')",
    signed_out_marker="input[name=email]",
    protected_redirect="/login",
    guest_redirect="/",
)
"""The console's sign-in form, located by its field names since it carries no test ids.

The submit button is scoped to the form holding the password field. The signed-in home page
renders the create-organization form, whose own submit button would otherwise match, so the
shared sign-in wait for the submit button to detach would race the org list loading.
"""


def pytest_e2e_login_form(env: E2EEnvironment) -> LoginForm:
    """Where the console's sign-in form lives and which elements prove a sign-in or sign-out.

    Args:
        env: The run's environment; every environment serves the same form.

    Returns:
        The console's login form.
    """
    del env
    return CONSOLE_LOGIN_FORM


@pytest.fixture(scope="session")
def browser_artifacts_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Keep browser traces and screenshots out of the directory the shared e2e workflow uploads.

    Replaces the `webbpulse.e2e.browser` fixture of the same name in every environment and ignores
    `E2E_BROWSER_ARTIFACTS_DIR`. This repository is public, so its workflow artifacts are too, and
    a Playwright trace can hold the staging gate cookies and a signed-in session's tokens (SEC-88).
    webbpulse 0.246.0 scrubs them from traces (PLAT-991); this stays until the shared workflow also
    scans the artifacts before it uploads them (PLAT-1014).

    Args:
        tmp_path_factory: Makes directories under pytest's base temporary directory.

    Returns:
        A temporary directory outside `backend/`.
    """
    return tmp_path_factory.mktemp("e2e-browser-artifacts")
