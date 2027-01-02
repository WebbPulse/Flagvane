"""The page object of the console's sign-in page."""

from dataclasses import dataclass

from playwright.sync_api import Page, expect
from webbpulse.e2e import Credentials, E2EEnvironment, LoginForm
from webbpulse.e2e.browser import sign_in


@dataclass(frozen=True)
class SignInPage:
    """The sign-in form, and the user it signs in as.

    Attributes:
        page: The browser page showing it.
        form: Where the form's fields are.
        env: The run's environment.
        credentials: The user to sign in as. `repr=False` on its password keeps it out of reports.
    """

    page: Page
    form: LoginForm
    env: E2EEnvironment
    credentials: Credentials

    def open(self) -> "SignInPage":
        """Navigate to the sign-in page and wait for the form to accept input.

        Returns:
            This page object.
        """
        self.page.goto(self.form.path, wait_until="domcontentloaded")
        expect(self.page.locator(self.form.email)).to_be_editable()
        return self

    def sign_in(self) -> None:
        """Sign in through the form and wait for the signed-in console to settle."""
        sign_in(self.page, self.form, self.env, self.credentials)

    def submit(self) -> None:
        """Fill and submit the open form without waiting for a session, for a sign-in that is refused."""
        self.page.fill(self.form.email, self.credentials.email)
        self.page.fill(self.form.password, self.credentials.password)
        self.page.click(self.form.submit)
