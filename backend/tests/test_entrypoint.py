"""Tests for the Lambda Web Adapter entrypoint."""

import json
import logging
from collections.abc import Iterator
from http import HTTPStatus

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import entrypoint


@pytest.fixture(autouse=True)
def unconfigured_logging(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Start as a new process does, with logging not configured, and restore the root logger after.

    Args:
        monkeypatch: Clears the shared package's configured flag.

    Yields:
        Nothing.
    """
    monkeypatch.setattr("webbpulse.logging._CONFIGURED", False)
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    root.setLevel(logging.WARNING)
    yield
    root.handlers[:] = handlers
    root.setLevel(level)


@pytest.mark.usefixtures("identity_client")
def test_a_failed_login_is_logged_to_stdout_as_json(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The process the entrypoint starts writes ``login.failure`` where CloudWatch reads it."""

    def fail_a_login(app: FastAPI) -> None:
        """Answer one bad login instead of serving.

        Args:
            app: The application the entrypoint would serve.
        """
        with TestClient(app, base_url="https://testserver") as client:
            refused = client.post(
                "/api/auth/login", json={"email": "nobody@example.com", "password": "not the password"}
            )
        assert refused.status_code == HTTPStatus.UNAUTHORIZED

    monkeypatch.setattr(entrypoint, "run_uvicorn", fail_a_login)

    entrypoint.main()

    output = capsys.readouterr().out
    records = [json.loads(line) for line in output.splitlines()]
    failures = [record for record in records if record.get("event") == "login.failure"]
    assert [(record["level"], record["service"], record["environment"]) for record in failures] == [
        ("INFO", "flagvane-api", "test")
    ]
    assert "nobody@example.com" not in output
    assert "not the password" not in output


def test_main_serves_the_application_with_uvicorn(monkeypatch: pytest.MonkeyPatch) -> None:
    """The entrypoint hands a built FastAPI application to the shared uvicorn runner."""
    served: list[FastAPI | str] = []

    def fake_run_uvicorn(app: FastAPI | str) -> None:
        """Record the application instead of serving it.

        Args:
            app: The application the entrypoint would serve.
        """
        served.append(app)

    monkeypatch.setattr(entrypoint, "run_uvicorn", fake_run_uvicorn)

    entrypoint.main()

    assert len(served) == 1
    assert isinstance(served[0], FastAPI)
