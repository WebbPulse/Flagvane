"""Load the shared `webbpulse.e2e` plugin and its page-load harness, and say how the console signs in."""

from webbpulse.e2e import E2EEnvironment, LoginForm

pytest_plugins = ["webbpulse.e2e", "webbpulse.e2e.page_budget"]

CONSOLE_LOGIN_FORM = LoginForm(
    path="/login",
    email="input[name=email]",
    password="input[name=password]",  # noqa: S106
    submit="form button[type=submit]",
    signed_in_marker="header button:has-text('Sign out')",
    sign_out="header button:has-text('Sign out')",
    signed_out_marker="input[name=email]",
    protected_redirect="/login",
    guest_redirect="/",
)
"""The console's sign-in form, located by its field names since it carries no test ids."""


def pytest_e2e_login_form(env: E2EEnvironment) -> LoginForm:
    """Where the console's sign-in form lives and which elements prove a sign-in or sign-out.

    Args:
        env: The run's environment; every environment serves the same form.

    Returns:
        The console's login form.
    """
    del env
    return CONSOLE_LOGIN_FORM
