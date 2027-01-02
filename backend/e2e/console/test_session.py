"""The console session on a real sign-in: it survives a reload and a renewal, and refuses an unreadable account.

The user signs in through the real form and the real issuer answers every token. The renewal is the
console's own: the browser's clock is moved past the renewal point and its timer does the rest. Only
the refusal cases alter a token, by removing the subject the real issuer always writes.

The journey reads and never writes, so it also runs on the local stack's read-only run. Everywhere
but production it fails, rather than skips, when the run has no user for it. No token reaches an
assertion message: subjects and headers are compared before they are asserted on.
"""

from typing import Final

import pytest
from playwright.sync_api import Page, expect
from webbpulse.e2e import Credentials, E2EEnvironment, LoginForm
from webbpulse.e2e.identity import DEFAULT_LOGIN_PATH, DEFAULT_REFRESH_PATH

from e2e.console.session_page import SessionPage
from e2e.console.session_user import missing_session_user, session_journey_skips
from e2e.console.sign_in_page import SignInPage

pytestmark = pytest.mark.e2e_signed_in_read_only

ACCOUNT_UNKNOWN: Final = "We could not confirm which account this is, so you are signed out. Try signing in again."
"""What the console says when it refuses a token that does not name its account."""

SETTLE_MILLISECONDS: Final = 3000
"""How long a refused page is watched for a second load."""

SIGNED_IN_HEADING: Final = "Choose an organization"
"""The heading of the page a sign-in lands on."""


@pytest.fixture
def session_user(request: pytest.FixtureRequest, e2e_env: E2EEnvironment) -> Credentials:
    """The user the journey signs in as, failing the run when it has none of its own.

    Args:
        request: Resolves the run's credentials once the run is known to sign in.
        e2e_env: The run's environment.

    Returns:
        The run's user.
    """
    if session_journey_skips(e2e_env):
        pytest.skip("Production has no end-to-end user to sign in as.")
    if not (e2e_env.signs_in or e2e_env.signs_in_read_only):
        pytest.fail(missing_session_user(e2e_env, ephemeral=False))
    user: Credentials = request.getfixturevalue("credentials")
    if reason := missing_session_user(e2e_env, ephemeral=user.ephemeral):
        pytest.fail(reason)
    return user


@pytest.fixture
def session(session_user: Credentials, console_page: Page) -> SessionPage:
    """A fresh page whose clock a test can move, watched for loads and API requests.

    Args:
        session_user: Requested first, so a run without a user fails before opening a page.
        console_page: The fresh page.

    Returns:
        The watched page.
    """
    del session_user
    console_page.clock.install()
    return SessionPage(console_page)


@pytest.fixture
def form(session: SessionPage, login_form: LoginForm, e2e_env: E2EEnvironment, session_user: Credentials) -> SignInPage:
    """The sign-in form on the watched page.

    Args:
        session: The watched page.
        login_form: The console's login form.
        e2e_env: The run's environment.
        session_user: The run's user.

    Returns:
        The page object, not yet opened.
    """
    return SignInPage(session.page, login_form, e2e_env, session_user)


def _expect_signed_in(session: SessionPage) -> None:
    """Wait for the signed-in landing page.

    Args:
        session: The watched page.
    """
    expect(session.page.get_by_role("heading", name=SIGNED_IN_HEADING)).to_be_visible()


def _expect_refused(session: SessionPage, form: LoginForm, *, loads: int) -> None:
    """Check the page rests on the sign-in form with the reason, and does not load again.

    Args:
        session: The watched page.
        form: The console's login form.
        loads: How many documents the page should have loaded since its count was restarted.
    """
    expect(session.page.get_by_text(ACCOUNT_UNKNOWN)).to_be_visible()
    expect(session.page.locator(form.email)).to_be_editable()
    session.page.wait_for_timeout(SETTLE_MILLISECONDS)
    expect(session.page.get_by_text(ACCOUNT_UNKNOWN)).to_be_visible()
    assert session.loads == loads  # noqa: S101


def test_a_session_survives_a_reload_and_a_renewal(session: SessionPage, form: SignInPage) -> None:
    """One account holds the page through sign-in, a reload and a renewal, and requests use the renewed token."""
    signed_in = session.sign_in(form.sign_in)
    _expect_signed_in(session)

    session.restart_count()
    reloaded = session.reload()
    _expect_signed_in(session)

    renewed = session.renew(reloaded)
    session.bearers.clear()
    session.page.get_by_role("link", name="Privacy Policy").click()
    expect(session.page.get_by_role("heading", name="Privacy Policy", level=2)).to_be_visible()
    with session.page.expect_response(lambda response: response.url.endswith("/me/orgs")) as orgs:
        session.page.go_back()
    _expect_signed_in(session)

    assert orgs.value.ok  # noqa: S101
    assert session.loads == 1  # noqa: S101
    subjects = [answer.subject for answer in (signed_in, reloaded, renewed)]
    names_an_account = all(subjects)
    is_one_account = len(set(subjects)) == 1
    is_a_new_token = renewed.access_token != reloaded.access_token
    requests_use_it = set(session.bearers) == {f"Bearer {renewed.access_token}"}
    assert names_an_account  # noqa: S101
    assert is_one_account  # noqa: S101
    assert is_a_new_token  # noqa: S101
    assert requests_use_it  # noqa: S101


def test_a_sign_in_whose_token_names_no_account_is_refused(session: SessionPage, form: SignInPage) -> None:
    """The form stays, says why, and the page does not load again."""
    session.refuse_tokens_from(DEFAULT_LOGIN_PATH)
    form.open()
    session.restart_count()

    form.submit()

    _expect_refused(session, form.form, loads=0)


def test_a_page_load_whose_token_names_no_account_is_refused(session: SessionPage, form: SignInPage) -> None:
    """The page lands on sign-in with the reason after the one load the visitor asked for."""
    session.sign_in(form.sign_in)
    _expect_signed_in(session)
    session.refuse_tokens_from(DEFAULT_REFRESH_PATH)
    session.restart_count()

    session.page.reload(wait_until="domcontentloaded")

    _expect_refused(session, form.form, loads=1)


def test_a_renewal_whose_token_names_no_account_is_refused(session: SessionPage, form: SignInPage) -> None:
    """A signed-in page lands on sign-in with the reason, without loading again."""
    signed_in = session.sign_in(form.sign_in)
    _expect_signed_in(session)
    session.refuse_tokens_from(DEFAULT_REFRESH_PATH)
    session.restart_count()

    session.pass_renewal_point(signed_in)

    _expect_refused(session, form.form, loads=0)
