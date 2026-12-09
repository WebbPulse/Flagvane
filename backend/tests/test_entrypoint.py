"""Tests for the Lambda Web Adapter entrypoint."""

import pytest
from fastapi import FastAPI

from app import entrypoint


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
