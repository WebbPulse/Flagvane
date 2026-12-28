"""Only a staging or production run writes browser artifacts where the shared workflows upload them (SEC-89)."""

import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Final

import pytest

E2E_CONFTEST: Final = Path(__file__).resolve().parents[1] / "e2e" / "conftest.py"
UPLOADED_DIRECTORY: Final = "e2e-browser-artifacts"
"""The folder of the suite's working directory that the shared workflows upload."""

SUITE_ENVIRONMENT: Final[dict[str, str]] = {
    "E2E_API_BASE_URL": "http://127.0.0.1:9",
    "E2E_WEB_BASE_URL": "http://127.0.0.1:9",
    "E2E_AWS_REGION": "us-west-2",
    "E2E_API_ID": "abc123",
    "E2E_ACCESS_LOG_GROUP": "/aws/apigateway/example",
    "E2E_RUN_ID": "1234567890-1",
    "E2E_READ_ONLY": "true",
}
WRITING_SUITE: Final = '''
def test_probe(browser_artifacts_dir):
    """Leave one file where a failed case's trace would go."""
    (browser_artifacts_dir / "probe-trace.zip").write_bytes(b"trace")
'''


def _uploaded_files(directory: Path, environment: str) -> list[str]:
    """Run a suite under Flagvane's own e2e conftest and list what the workflow would upload.

    Args:
        directory: The suite's working directory.
        environment: The run's `E2E_ENVIRONMENT`.

    Returns:
        The names of the files in the uploaded folder.
    """
    suite = directory / "suite"
    suite.mkdir()
    shutil.copy(E2E_CONFTEST, suite / "conftest.py")
    (suite / "test_probe.py").write_text(WRITING_SUITE, encoding="utf-8")
    result = subprocess.run(  # noqa: S603
        [
            sys.executable,
            "-m",
            "pytest",
            "-p",
            "no:cacheprovider",
            f"--rootdir={suite}",
            f"--basetemp={directory / 'temporary'}",
            str(suite / "test_probe.py"),
        ],
        cwd=suite,
        env={"PATH": os.environ["PATH"], **SUITE_ENVIRONMENT, "E2E_ENVIRONMENT": environment},
        capture_output=True,
        text=True,
        check=False,
    )
    assert "1 passed" in result.stdout, result.stdout + result.stderr
    assert list(directory.rglob("probe-trace.zip"))
    return [path.name for path in (suite / UPLOADED_DIRECTORY).rglob("*") if path.is_file()]


@pytest.mark.parametrize("environment", ["staging", "production"])
def test_a_deployed_run_writes_where_the_workflow_uploads(tmp_path: Path, environment: str) -> None:
    """A failed staging or production case's trace reaches the scanned upload.

    Args:
        tmp_path: Holds the suite.
        environment: The deployed environment.
    """
    assert _uploaded_files(tmp_path, environment) == ["probe-trace.zip"]


@pytest.mark.parametrize("environment", ["local", "preview"])
def test_any_other_run_uploads_nothing(tmp_path: Path, environment: str) -> None:
    """The local stack's run, and any environment not named as deployed, keeps its artifacts to itself.

    Args:
        tmp_path: Holds the suite.
        environment: The environment.
    """
    assert _uploaded_files(tmp_path, environment) == []
