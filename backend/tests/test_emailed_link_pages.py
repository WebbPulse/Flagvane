"""A failing emailed-link journey leaves no token or password in pytest's output or JUnit report."""

import pytest

pytest_plugins = ["pytester"]

LIVE_PART = "live-token-value"

FAILING_JOURNEY = """
import pytest
from playwright.sync_api import Error
from webbpulse.e2e import LoginForm

from e2e.console.emailed_link_pages import EmailedLinkPages, private_step
from e2e.mail_inbox import MailedLink

URL = "https://staging.flagvane.dev/verify-email?token=" + "-".join(["live", "token", "value"])


class StuckPage:
    def __repr__(self):
        return f"<Page url={URL!r}>"

    def goto(self, url, **options):
        raise Error(f"Page.goto: Timeout navigating to {url}")


@pytest.fixture
def pages():
    return EmailedLinkPages(StuckPage(), LoginForm(path="/login"))


@pytest.fixture
def console_page():
    return StuckPage()


def read(secret):
    raise ValueError(secret)


def test_stuck_link(console_page, pages):
    pages.verify(MailedLink(URL))


def test_unreadable_secret(console_page):
    with private_step("Reading a secret"):
        read(URL)


def test_failed_cleanup(pages):
    try:
        pages.verify(MailedLink(URL))
    finally:
        raise RuntimeError("cleanup")
"""


def test_failing_journey_shows_no_token(pytester: pytest.Pytester) -> None:
    pytester.makepyfile(FAILING_JOURNEY)

    result = pytester.runpytest_inprocess("--junitxml=report.xml", "-rA")
    output = result.stdout.str() + result.stderr.str()
    report = (pytester.path / "report.xml").read_text()

    result.assert_outcomes(failed=3)
    for shown in (output, report):
        assert "Verifying the address through the emailed link failed with Error" in shown
        assert "Reading a secret failed with ValueError" in shown
        assert LIVE_PART not in shown
