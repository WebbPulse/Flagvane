"""A failed console journey leaves one masked screenshot, and production never leaves any."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import cast

import pytest
from playwright.sync_api import Error, Page
from webbpulse.e2e import E2EEnvironment, LoginForm

from e2e.conftest import CONSOLE_LOGIN_FORM
from e2e.console.failure_capture import NEW_SDK_KEY_SELECTOR, capture_page, should_capture

NODE_ID = "e2e/console/test_flag_toggle.py::test_toggle"


@dataclass
class RecordingPage:
    """Stands in for a Playwright page and keeps what a screenshot was asked for."""

    broken: bool = False
    masked: list[str] = field(default_factory=list)

    def locator(self, selector: str) -> str:
        """Stand a selector in for its locator."""
        return selector

    def screenshot(self, *, path: Path, full_page: bool, mask: list[str]) -> None:
        """Write a placeholder image, or fail as a crashed page does."""
        if self.broken:
            message = "page crashed"
            raise Error(message)
        assert full_page
        self.masked = mask
        path.write_bytes(b"png")


def _environment(name: str) -> E2EEnvironment:
    """An anonymous run's environment with the given name."""
    return E2EEnvironment(
        environment=name,
        api_base_url="https://api.example.test",
        web_base_url="https://example.test",
        aws_region="us-west-2",
        api_id="api",
        access_log_group="logs",
        user_email="",
        user_password="",
        run_id="1-1",
    )


@pytest.mark.parametrize(
    ("environment", "failed", "expected"),
    [("staging", True, True), ("staging", False, False), ("production", True, False)],
)
def test_only_a_failure_outside_production_is_captured(environment: str, *, failed: bool, expected: bool) -> None:
    """A passing journey and any production journey leave nothing."""
    assert should_capture(_environment(environment), failed=failed) is expected


def test_the_screenshot_masks_the_secrets_and_is_named_after_the_test(tmp_path: Path) -> None:
    """The file lands in the given directory with both sign-in fields and a shown SDK key painted over."""
    page = RecordingPage()
    form: LoginForm = CONSOLE_LOGIN_FORM

    written = capture_page(cast("Page", page), form, tmp_path, NODE_ID)

    assert written is not None
    assert written.parent == tmp_path
    assert written.suffix == ".png"
    assert "test_toggle" in written.name
    assert written.read_bytes() == b"png"
    assert page.masked == [form.email, form.password, NEW_SDK_KEY_SELECTOR]


def test_a_page_that_cannot_paint_warns_instead_of_raising(tmp_path: Path) -> None:
    """A crashed page leaves no file and does not replace the journey's own failure."""
    with pytest.warns(UserWarning, match="page crashed"):
        written = capture_page(cast("Page", RecordingPage(broken=True)), CONSOLE_LOGIN_FORM, tmp_path, NODE_ID)

    assert written is None
    assert list(tmp_path.iterdir()) == []
