"""The local stack's stand-in for the gateway authorizer: where it serves, and everywhere it refuses to."""

from http import HTTPStatus
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from webbpulse.identity import DynamoUsersRepository, User

import app
from app.config import get_settings
from app.main import create_app
from e2e import local_app
from e2e.local_app import NotLocalError, build_local_app
from tests.conftest import IDENTITY_PREFIX

EMAIL = "owner@example.com"
PASSWORD = "correct horse battery staple 42"  # noqa: S105
DEPLOY_WORKFLOW = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "deploy-backend.yml"


@pytest.fixture
def local_environment(identity_client: TestClient, monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    """The environment of a signed-in local stack, over the test tables.

    Args:
        identity_client: Switches the identity routes on and creates their tables.
        monkeypatch: Names both environments local.

    Returns:
        The patcher, for a test to break one setting.
    """
    del identity_client
    monkeypatch.setenv("ENVIRONMENT", "local")
    monkeypatch.setenv("IDENTITY_ENVIRONMENT", "local")
    get_settings.cache_clear()
    return monkeypatch


def _sign_in(client: TestClient) -> str:
    """Register, verify and sign in a user.

    Args:
        client: The client to sign in through.

    Returns:
        The access token.
    """
    client.post("/api/auth/register", json={"email": EMAIL, "password": PASSWORD})
    users: DynamoUsersRepository[User] = DynamoUsersRepository(prefix=IDENTITY_PREFIX)
    user = users.get_by_email(EMAIL)
    assert user is not None
    users.update(user.id, email_verified=True)
    token: str = client.post("/api/auth/login", json={"email": EMAIL, "password": PASSWORD}).json()["access_token"]
    return token


@pytest.mark.parametrize("environment", ["staging", "production", "test", None])
def test_it_does_not_start_outside_local(local_environment: pytest.MonkeyPatch, environment: str | None) -> None:
    """Every deployed environment, and an unset one, gets an error instead of an application."""
    if environment is None:
        local_environment.delenv("ENVIRONMENT")
    else:
        local_environment.setenv("ENVIRONMENT", environment)
    get_settings.cache_clear()

    with pytest.raises(NotLocalError):
        build_local_app()


def test_it_does_not_start_for_an_issuer_that_is_not_local(local_environment: pytest.MonkeyPatch) -> None:
    """A deployment mislabelled local still gets no application, on the issuer's own environment."""
    local_environment.setenv("IDENTITY_ENVIRONMENT", "test")

    with pytest.raises(ValueError, match="refuses environment 'test'"):
        build_local_app()


@pytest.mark.usefixtures("local_environment")
def test_it_serves_the_tokens_it_issued_and_no_others() -> None:
    """A signed-in request reaches the API, and a tampered token or none at all is refused."""
    with TestClient(build_local_app(), base_url="https://testserver") as client:
        token = _sign_in(client)
        header, payload, signature = token.split(".")
        forged = f"{header}.{payload}.{signature[::-1]}"

        answers = [
            client.get("/me/orgs", headers={"authorization": f"Bearer {value}"}).status_code
            for value in (token, forged)
        ]

        assert answers == [HTTPStatus.OK, HTTPStatus.UNAUTHORIZED]
        assert client.get("/me/orgs").status_code == HTTPStatus.UNAUTHORIZED


@pytest.mark.usefixtures("local_environment")
def test_the_deployed_application_never_checks_tokens_itself() -> None:
    """The application the release runs honours no bearer token on its own, even set to local."""
    with TestClient(create_app(), base_url="https://testserver") as client:
        token = _sign_in(client)

        response = client.get("/me/orgs", headers={"authorization": f"Bearer {token}"})

        assert response.status_code == HTTPStatus.UNAUTHORIZED


def test_the_release_leaves_it_out() -> None:
    """The release zip carries only the application package and its start script, and neither holds this module."""
    lines = DEPLOY_WORKFLOW.read_text().splitlines()
    start = next(index for index, line in enumerate(lines) if line.strip() == "source-paths: |") + 1
    shipped = [line.strip() for line in lines[start : start + 3] if line.strip().startswith("backend/")]
    package = Path(app.__path__[0])

    assert shipped == ["backend/app", "backend/run.sh"]
    assert not Path(local_app.__file__).is_relative_to(package)
    assert not [path for path in package.rglob("*.py") if "LocalAuthorizerMiddleware" in path.read_text()]
