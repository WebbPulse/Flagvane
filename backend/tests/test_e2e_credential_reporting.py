"""A failing e2e run reports no credential: not in the shared client's repr, the log or the junit file."""

import shutil
import subprocess
import sys
from pathlib import Path
from typing import Final

import pytest
from webbpulse.e2e.client import E2EClient

E2E_CONFTEST: Final = Path(__file__).resolve().parents[1] / "e2e" / "conftest.py"
FAKE_GATE_VALUE: Final = "fake-gate-header-value"
SUITE_ENVIRONMENT: Final[dict[str, str]] = {
    "E2E_API_BASE_URL": "http://127.0.0.1:9",
    "E2E_WEB_BASE_URL": "http://127.0.0.1:9",
    "E2E_AWS_REGION": "us-west-2",
    "E2E_API_ID": "abc123",
    "E2E_ACCESS_LOG_GROUP": "/aws/apigateway/example",
    "E2E_RUN_ID": "1234567890-1",
    "E2E_USER_EMAIL": "e2e@example.invalid",
    "E2E_USER_PASSWORD": "not-a-real-password",
    "E2E_READ_ONLY": "true",
    "PROBE_GATE_VALUE": FAKE_GATE_VALUE,
}
FAILING_SUITE: Final = '''
import os

from webbpulse.e2e.client import E2EClient


def call_the_api(client, gate_value):
    """Fail with the client in the assertion and the gate value in the frame."""
    assert client is None


def test_probe():
    """Hand a gated client to a helper that fails."""
    gate_value = os.environ["PROBE_GATE_VALUE"]
    call_the_api(
        E2EClient(base_url="https://api.example.invalid", gate_headers={"x-origin-verify": gate_value}),
        gate_value,
    )
'''


def test_the_client_repr_leaves_out_the_gate_header() -> None:
    """Formatting the client shows where it points but not the header that opens the gate."""
    client = E2EClient(base_url="https://api.example.invalid", gate_headers={"x-origin-verify": FAKE_GATE_VALUE})

    assert client.gate_headers["x-origin-verify"] == FAKE_GATE_VALUE
    for shown in (repr(client), str(client), f"{client}"):
        assert "https://api.example.invalid" in shown
        assert FAKE_GATE_VALUE not in shown


@pytest.mark.parametrize("environment", ["staging", "production"])
@pytest.mark.parametrize("arguments", [(), ("--showlocals", "--tb=long")], ids=["default", "verbose"])
def test_a_failing_deployed_run_reports_no_gate_header(
    tmp_path: Path, environment: str, arguments: tuple[str, ...]
) -> None:
    """Under Flagvane's own e2e conftest, neither the log nor the junit file shows the header.

    Args:
        tmp_path: Holds the failing suite and its report.
        environment: The deployed environment the run names.
        arguments: Extra pytest arguments asking for more detail.
    """
    shutil.copy(E2E_CONFTEST, tmp_path / "conftest.py")
    (tmp_path / "test_probe.py").write_text(FAILING_SUITE, encoding="utf-8")
    junit = tmp_path / "e2e-results.xml"

    result = subprocess.run(  # noqa: S603
        [
            sys.executable,
            "-m",
            "pytest",
            "-p",
            "no:cacheprovider",
            f"--rootdir={tmp_path}",
            f"--junitxml={junit}",
            *arguments,
            "test_probe.py",
        ],
        cwd=tmp_path,
        env={**SUITE_ENVIRONMENT, "E2E_ENVIRONMENT": environment, "HOME": str(tmp_path)},
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    report = result.stdout + result.stderr + junit.read_text(encoding="utf-8")

    assert result.returncode == pytest.ExitCode.TESTS_FAILED, report
    assert "E2EClient(" in report
    assert FAKE_GATE_VALUE not in report
