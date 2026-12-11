"""End-to-end check that a deployed API answers its health route."""

import os
from http import HTTPStatus

import httpx
import pytest


@pytest.fixture
def api_base_url() -> str:
    """The base URL of the API under test, from ``E2E_API_BASE_URL``.

    Returns:
        The base URL without a trailing slash.
    """
    value = os.environ.get("E2E_API_BASE_URL", "").strip().rstrip("/")
    if not value:
        pytest.fail("E2E_API_BASE_URL is not set, so there is no API to test.")
    return value


def test_health_answers_ok(api_base_url: str) -> None:
    """The deployed API answers GET /health with 200 and status ok."""
    response = httpx.get(f"{api_base_url}/health", timeout=30.0)

    assert response.status_code == HTTPStatus.OK  # noqa: S101
    assert response.json()["status"] == "ok"  # noqa: S101
