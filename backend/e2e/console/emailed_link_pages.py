"""The page objects of the console pages a new person passes through on their way in by email.

A Playwright error quotes the URLs it visited, a page's `repr` carries the URL it is on, and
pytest prints a failing function's arguments. These pages are opened by links holding live
tokens, so every step fails with its own name and no traceback, and `repr` leaves the tab out.
"""

import re
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Final

import pytest
from playwright.sync_api import Page, expect
from webbpulse.e2e import Credentials, E2EEnvironment, LoginForm
from webbpulse.e2e.browser import sign_in

from e2e.mail_inbox import MailedLink

REGISTER_PATH: Final = "/register"
VERIFIED_URL: Final = re.compile(r"^https://[^/]+/login\?verified=1$")
"""Where the console sends a visitor whose link verified their address."""

SIGN_IN_URL: Final = re.compile(r"^https://[^/]+/login$")
"""Where the console sends a signed-out visitor who opened an invite, the token out of the URL."""


@contextmanager
def private_step(name: str) -> Iterator[None]:
    """Run a step that handles a token or password, failing with its name and the error's type alone.

    The failure carries no traceback, so neither the log nor the JUnit report shows what the
    step was given. It is raised rather than made by `pytest.fail`, which would chain the
    original error.

    Args:
        name: What the step does.

    Yields:
        Nothing.
    """
    try:
        yield
    except Exception as error:  # noqa: BLE001
        msg = f"{name} failed with {type(error).__name__}; its details may hold a live token and are withheld."
        raise pytest.fail.Exception(msg, pytrace=False) from None


@dataclass(frozen=True)
class EmailedLinkPages:
    """The registration, verification and invite pages in one browser tab.

    Attributes:
        page: The tab, kept out of `repr` because it may be on a link holding a live token.
        form: The console's sign-in form, whose field names the registration form shares.
    """

    page: Page = field(repr=False)
    form: LoginForm

    def register(self, credentials: Credentials) -> None:
        """Register through the form and wait to be told to check the inbox.

        Args:
            credentials: The new account's address and password.
        """
        with private_step("Registering through the console"):
            self.page.goto(REGISTER_PATH, wait_until="domcontentloaded")
            self.page.locator(self.form.email).fill(credentials.email)
            self.page.locator(self.form.password).fill(credentials.password)
            self.page.get_by_role("button", name="Create account", exact=True).click()
            expect(self.page.get_by_role("heading", name="Check your email", exact=True)).to_be_visible()

    def verify(self, link: MailedLink) -> None:
        """Open a verification link and wait for sign-in to say the address is verified.

        Args:
            link: The mailed link.
        """
        with private_step("Verifying the address through the emailed link"):
            self.page.goto(link.url, wait_until="domcontentloaded")
            self.page.wait_for_url(VERIFIED_URL)

    def open_invite_signed_out(self, link: MailedLink) -> None:
        """Open an invite link without a session and wait to be sent to sign in.

        Args:
            link: The mailed link.
        """
        with private_step("Opening the emailed invite link signed out"):
            self.page.goto(link.url, wait_until="domcontentloaded")
            self.page.wait_for_url(SIGN_IN_URL)

    def sign_in(self, env: E2EEnvironment, credentials: Credentials) -> None:
        """Sign in through the console's form.

        Args:
            env: The run's environment.
            credentials: The account to sign in as.
        """
        with private_step("Signing in through the console"):
            sign_in(self.page, self.form, env, credentials)

    def accept_invite(self, org_name: str) -> None:
        """Accept the invite waiting in the tab and wait to be told the org was joined.

        Args:
            org_name: The org's name.
        """
        with private_step("Accepting the invite"):
            self.page.get_by_role("button", name="Accept invite", exact=True).click()
            expect(self.page.get_by_role("heading", name=f"You joined {org_name}", exact=True)).to_be_visible()
