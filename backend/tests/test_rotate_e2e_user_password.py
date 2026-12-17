"""Tests for the staging e2e user's per-run password, run against the real identity routes over moto tables."""

import io
from http import HTTPStatus
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from webbpulse.identity import CredentialStore, DynamoUsersRepository, User, dynamo_stores

from scripts.rotate_e2e_user_password import (
    PASSWORD_VARIABLE,
    Register,
    RotationRefusedError,
    ensure_user,
    generate_password,
    http_register,
    run,
)
from tests.conftest import IDENTITY_PREFIX

EMAIL = "e2e-user@example.com"
PASSWORD = "generated e2e secret 7f3a9c"  # noqa: S105
LEAKED_PASSWORD = "the value that leaked 1"  # noqa: S105


@pytest.fixture
def users(identity_client: TestClient) -> DynamoUsersRepository[User]:
    """The repository over the identity ``users`` table the client's routes write.

    Args:
        identity_client: Creates the identity tables and serves the routes.

    Returns:
        The repository.
    """
    del identity_client
    return DynamoUsersRepository(prefix=IDENTITY_PREFIX)


@pytest.fixture
def credentials(identity_client: TestClient) -> CredentialStore:
    """The credential store over the identity ``credentials`` table the client's routes read.

    Args:
        identity_client: Creates the identity tables and serves the routes.

    Returns:
        The store.
    """
    del identity_client
    return dynamo_stores(IDENTITY_PREFIX).require_credentials()


@pytest.fixture
def calls() -> list[str]:
    """The addresses registration was called with, in order.

    Returns:
        An empty list the ``register`` fixture appends to.
    """
    return []


@pytest.fixture
def register(identity_client: TestClient, calls: list[str]) -> Register:
    """A ``Register`` that posts to the in-process identity routes and records each call.

    Args:
        identity_client: The client serving ``/api/auth``.
        calls: Receives each registered address.

    Returns:
        The callable.
    """

    def post(email: str, password: str) -> int:
        """Post one registration to the test client.

        Args:
            email: The address.
            password: The password.

        Returns:
            The response status.
        """
        calls.append(email)
        return identity_client.post("/api/auth/register", json={"email": email, "password": password}).status_code

    return post


@pytest.fixture
def github_env(tmp_path: Path) -> Path:
    """An empty stand-in for the runner's ``$GITHUB_ENV`` file.

    Args:
        tmp_path: The test's temporary directory.

    Returns:
        The file's path.
    """
    path = tmp_path / "github_env"
    path.touch()
    return path


def _environ(github_env: Path, **overrides: str) -> dict[str, str]:
    """A complete staging environment with some values replaced.

    Args:
        github_env: The ``$GITHUB_ENV`` file.
        **overrides: Variables to set or replace.

    Returns:
        The environment.
    """
    return {
        "E2E_ENVIRONMENT": "staging",
        "E2E_API_BASE_URL": "https://api.example.com",
        "E2E_USER_EMAIL": EMAIL,
        "IDENTITY_TABLE_PREFIX": IDENTITY_PREFIX,
        "GITHUB_ENV": str(github_env),
    } | overrides


def _signs_in(client: TestClient, password: str) -> bool:
    """Whether the e2e user can sign in with a password.

    Args:
        client: The client serving ``/api/auth``.
        password: The password to try.

    Returns:
        True when the login route accepts it.
    """
    response = client.post("/api/auth/login", json={"email": EMAIL, "password": password})
    return response.status_code == HTTPStatus.OK


def _exported_password(github_env: Path) -> str:
    """Read the single password line a run appended to ``$GITHUB_ENV``.

    Args:
        github_env: The file.

    Returns:
        The exported value.
    """
    lines = github_env.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    name, _, value = lines[0].partition("=")
    assert name == PASSWORD_VARIABLE
    return value


def test_a_missing_user_is_registered_verified_and_signs_in(
    identity_client: TestClient,
    users: DynamoUsersRepository[User],
    credentials: CredentialStore,
    register: Register,
) -> None:
    """The first run creates the user through registration and confirms it, so sign-in works."""
    assert ensure_user(users, credentials, register, EMAIL, PASSWORD) == "created"

    user = users.get_by_email(EMAIL)
    assert user is not None
    assert user.email_verified
    assert _signs_in(identity_client, PASSWORD)


def test_an_existing_user_gets_the_new_password_and_the_old_one_stops_working(
    identity_client: TestClient,
    users: DynamoUsersRepository[User],
    credentials: CredentialStore,
    register: Register,
    calls: list[str],
) -> None:
    """A later run replaces the password without registering, which kills a leaked value."""
    ensure_user(users, credentials, register, EMAIL, LEAKED_PASSWORD)
    calls.clear()

    assert ensure_user(users, credentials, register, EMAIL, PASSWORD) == "rotated"

    assert calls == []
    assert _signs_in(identity_client, PASSWORD)
    assert not _signs_in(identity_client, LEAKED_PASSWORD)


def test_an_unverified_user_left_by_an_interrupted_run_is_verified_and_rotated(
    identity_client: TestClient,
    users: DynamoUsersRepository[User],
    credentials: CredentialStore,
    register: Register,
    calls: list[str],
) -> None:
    """A run that registered and stopped before verifying is finished by the next one."""
    identity_client.post("/api/auth/register", json={"email": EMAIL, "password": LEAKED_PASSWORD})

    assert ensure_user(users, credentials, register, EMAIL, PASSWORD) == "rotated"

    assert calls == []
    user = users.get_by_email(EMAIL)
    assert user is not None
    assert user.email_verified
    assert _signs_in(identity_client, PASSWORD)


def test_a_registration_that_creates_nobody_is_refused(
    users: DynamoUsersRepository[User], credentials: CredentialStore
) -> None:
    """A rejected registration fails the run, naming the status and never the password."""

    def rejected(_email: str, _password: str) -> int:
        """Answer as a disabled registration route would.

        Args:
            _email: Ignored.
            _password: Ignored.

        Returns:
            403.
        """
        return HTTPStatus.FORBIDDEN

    with pytest.raises(RotationRefusedError, match="HTTP 403") as caught:
        ensure_user(users, credentials, rejected, EMAIL, PASSWORD)

    assert PASSWORD not in str(caught.value)


def test_run_masks_before_anything_else_then_exports_the_password_that_signs_in(
    identity_client: TestClient, register: Register, github_env: Path
) -> None:
    """The mask is the first output, and the exported value is the one the user now has."""
    out = io.StringIO()

    assert run(_environ(github_env), out, register) == "created"
    assert run(_environ(github_env.with_name("second_env")), io.StringIO(), register) == "rotated"

    password = _exported_password(github_env)
    assert out.getvalue() == f"::add-mask::{password}\n"
    assert not _signs_in(identity_client, password)
    assert _signs_in(identity_client, _exported_password(github_env.with_name("second_env")))


def test_each_run_generates_a_different_password() -> None:
    """Two runs never share a value."""
    first, second = generate_password(), generate_password()

    assert first != second
    assert len(first) >= 40


@pytest.mark.parametrize("environment", ["production", "prod", "", "test"])
def test_every_environment_but_staging_is_refused_before_generating(
    environment: str, calls: list[str], github_env: Path
) -> None:
    """Production and anything unnamed refuse before touching the API, the tables or the output."""
    out = io.StringIO()

    def unreachable(email: str, _password: str) -> int:
        """Record a call that must not happen.

        Args:
            email: The address.
            _password: Ignored.

        Returns:
            200.
        """
        calls.append(email)
        return HTTPStatus.OK

    with pytest.raises(RotationRefusedError, match="only on staging"):
        run(_environ(github_env, E2E_ENVIRONMENT=environment), out, unreachable)

    assert calls == []
    assert out.getvalue() == ""
    assert github_env.read_text(encoding="utf-8") == ""


@pytest.mark.parametrize("missing", ["E2E_USER_EMAIL", "IDENTITY_TABLE_PREFIX", "GITHUB_ENV", "E2E_API_BASE_URL"])
def test_a_missing_variable_is_refused_before_generating(missing: str, github_env: Path) -> None:
    """Every variable the rotation needs must be present, and nothing is masked when one is not."""
    out = io.StringIO()

    with pytest.raises(RotationRefusedError, match=missing):
        run(_environ(github_env, **{missing: ""}), out)

    assert out.getvalue() == ""


def test_a_plain_http_api_is_refused() -> None:
    """The password is never posted over an unencrypted connection."""
    with pytest.raises(RotationRefusedError, match="https"):
        http_register("http://api.example.com")
