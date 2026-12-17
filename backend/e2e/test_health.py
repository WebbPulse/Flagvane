"""End-to-end check that a deployed API answers its health route."""

import os
from http import HTTPStatus

import httpx
import pytest

from e2e.gate import gate_headers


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


@pytest.fixture(scope="session")
def api_headers() -> dict[str, str]:
    """Headers every request to the API under test carries, the staging access gate's when it has one.

    Returns:
        The gate header in a gated staging environment, otherwise an empty mapping.
    """
    return gate_headers(os.environ)


def test_health_answers_ok(api_base_url: str, api_headers: dict[str, str]) -> None:
    """The deployed API answers GET /health with 200 and status ok."""
    response = httpx.get(f"{api_base_url}/health", headers=api_headers, timeout=30.0)

    assert response.status_code == HTTPStatus.OK  # noqa: S101
    assert response.json()["status"] == "ok"  # noqa: S101
