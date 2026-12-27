"""End-to-end check that a deployed API answers its health route."""

from http import HTTPStatus

from webbpulse.e2e.client import E2EClient


def test_health_answers_ok(anon: E2EClient) -> None:
    """The deployed API answers GET /health with 200 and status ok.

    Args:
        anon: The shared anonymous client, carrying the staging gate header where there is one.
    """
    response = anon.get("/health")

    assert response.status_code == HTTPStatus.OK  # noqa: S101
    assert response.json()["status"] == "ok"  # noqa: S101
