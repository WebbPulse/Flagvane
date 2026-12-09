"""Tests for the health route."""

from http import HTTPStatus

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import create_app


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    """A test client for an application built in the test environment.

    Args:
        monkeypatch: Sets the environment the settings read.

    Returns:
        A client bound to a freshly built application.
    """
    monkeypatch.setenv("ENVIRONMENT", "test")
    get_settings.cache_clear()
    return TestClient(create_app())


def test_health_answers_ok_with_service_and_environment(client: TestClient) -> None:
    """The health route answers 200 with the service name and environment."""
    response = client.get("/health")

    assert response.status_code == HTTPStatus.OK
    assert response.json() == {"status": "ok", "service": "flagvane-api", "environment": "test"}


def test_health_rejects_other_methods(client: TestClient) -> None:
    """The health route is read-only."""
    response = client.post("/health")

    assert response.status_code == HTTPStatus.METHOD_NOT_ALLOWED
