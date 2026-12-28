"""A screenshot of a failed console journey, saved in the run's browser artifacts directory.

The repository is public, so its workflow artifacts are too. A Playwright trace would carry
the session tokens and the staging gate cookies in its recorded headers, so none is taken: a
failure leaves only a picture of the page, with the sign-in fields and any new SDK key painted
over.
"""

import warnings
from pathlib import Path
from typing import Final

from playwright.sync_api import Error, Page
from webbpulse.e2e import E2EEnvironment, LoginForm
from webbpulse.e2e.browser import artifact_name

NEW_SDK_KEY_SELECTOR: Final = '[data-testid="sdk-key-secret"]'
"""Where the console shows a new SDK key's secret, the one time it does."""


def should_capture(env: E2EEnvironment, *, failed: bool) -> bool:
    """Whether a finished journey leaves a screenshot.

    Args:
        env: The run's environment.
        failed: Whether the journey failed.

    Returns:
        True for a failure anywhere but production, whose pages are never recorded.
    """
    return failed and not env.is_production


def capture_page(page: Page, form: LoginForm, directory: Path, node_id: str) -> Path | None:
    """Save a full-page screenshot with the sign-in fields and any SDK key secret masked, named after the test.

    A page too broken to paint must not replace the journey's own failure, so it only warns.

    Args:
        page: The page to capture.
        form: The sign-in form whose fields are masked.
        directory: The run's browser artifacts directory.
        node_id: The failed test's node id.

    Returns:
        The file written, or None when the page could not be captured.
    """
    destination = directory / f"{artifact_name(node_id)}.png"
    masked = [page.locator(form.email), page.locator(form.password), page.locator(NEW_SDK_KEY_SELECTOR)]
    try:
        page.screenshot(path=destination, full_page=True, mask=masked)
    except Error as error:
        warnings.warn(f"The failed page could not be captured: {error.message}", stacklevel=2)
        return None
    return destination
