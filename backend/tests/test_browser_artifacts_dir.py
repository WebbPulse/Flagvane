"""Browser traces and screenshots stay out of the directory the shared e2e workflow uploads (SEC-88)."""

from pathlib import Path

from webbpulse.e2e import browser

from e2e import conftest

BACKEND_DIR = Path(conftest.__file__).resolve().parents[1]
"""The suite's working directory, whose `e2e-browser-artifacts` folder the workflow uploads."""

browser_artifacts_dir = conftest.browser_artifacts_dir


def test_browser_artifacts_land_outside_the_uploaded_directory(browser_artifacts_dir: Path) -> None:
    """The override shares the plugin fixture's name and hands out a directory outside `backend/`."""
    assert hasattr(browser, "browser_artifacts_dir")
    assert browser_artifacts_dir.is_dir()
    assert not browser_artifacts_dir.resolve().is_relative_to(BACKEND_DIR)
