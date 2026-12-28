"""Load the shared `webbpulse.e2e` plugin and its page-load harness, and say how the console signs in."""

from pathlib import Path
from typing import Final

import pytest
from webbpulse.e2e import E2EEnvironment, LoginForm

pytest_plugins = ["webbpulse.e2e", "webbpulse.e2e.page_budget"]

UPLOADED_ENVIRONMENTS: Final = frozenset({"staging", "production"})
"""The `E2E_ENVIRONMENT` values whose workflow scans browser artifacts before uploading them."""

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
def browser_artifacts_dir(
    e2e_env: E2EEnvironment, browser_artifacts_dir: Path, tmp_path_factory: pytest.TempPathFactory
) -> Path:
    """Upload browser traces and screenshots from staging and production runs only.

    Wraps the `webbpulse.e2e.browser` fixture of the same name, whose directory the shared workflows
    upload from. This repository is public, so its workflow artifacts are too. The shared workflow
    scans the scrubbed traces for credentials before it uploads them (PLAT-1023). Only the
    environments listed in `UPLOADED_ENVIRONMENTS` need them published. Any other, the local stack
    included, keeps its artifacts in a temporary directory that no workflow uploads.

    Args:
        e2e_env: The run's environment.
        browser_artifacts_dir: The shared fixture's directory, which the workflows upload.
        tmp_path_factory: Makes directories under pytest's base temporary directory.

    Returns:
        The uploaded directory on a deployed run, and a temporary one otherwise.
    """
    if e2e_env.environment.lower() in UPLOADED_ENVIRONMENTS:
        return browser_artifacts_dir
    return tmp_path_factory.mktemp("e2e-browser-artifacts")
