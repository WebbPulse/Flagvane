"""Tests for the staging e2e user's per-run password, run against the real identity routes over moto tables."""

import os
import stat
import subprocess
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
    http_register,
    run,
)
from tests.conftest import IDENTITY_PREFIX

WRAPPER = Path(__file__).resolve().parents[1] / "scripts" / "rotate_e2e_user_password.sh"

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


def _environ(**overrides: str) -> dict[str, str]:
    """A complete staging environment with some values replaced.

    Args:
        **overrides: Variables to set or replace.

    Returns:
        The environment.
    """
    return {
        "E2E_ENVIRONMENT": "staging",
        "E2E_API_BASE_URL": "https://api.example.com",
        "E2E_USER_EMAIL": EMAIL,
        "E2E_USER_PASSWORD": PASSWORD,
        "IDENTITY_TABLE_PREFIX": IDENTITY_PREFIX,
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


def test_run_sets_the_given_password_on_staging(identity_client: TestClient, register: Register) -> None:
    """A complete staging environment creates the user with the password it was handed."""
    assert run(_environ(), register) == "created"
    assert run(_environ(E2E_USER_PASSWORD=LEAKED_PASSWORD), register) == "rotated"

    assert _signs_in(identity_client, LEAKED_PASSWORD)
    assert not _signs_in(identity_client, PASSWORD)


@pytest.mark.parametrize("environment", ["production", "prod", "", "test"])
def test_every_environment_but_staging_is_refused_before_any_call(environment: str, calls: list[str]) -> None:
    """Production and anything unnamed refuse before touching the API or the tables."""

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
        run(_environ(E2E_ENVIRONMENT=environment), unreachable)

    assert calls == []


@pytest.mark.parametrize("missing", ["E2E_USER_EMAIL", PASSWORD_VARIABLE, "IDENTITY_TABLE_PREFIX", "E2E_API_BASE_URL"])
def test_a_missing_variable_is_refused(missing: str) -> None:
    """Every variable the rotation needs must be present."""
    with pytest.raises(RotationRefusedError, match=missing):
        run(_environ(**{missing: ""}))


def _run_wrapper(tmp_path: Path, environment: str) -> tuple[subprocess.CompletedProcess[str], Path, Path]:
    """Run the shell wrapper with ``uv`` replaced by a stub that records the password it saw.

    Args:
        tmp_path: The test's temporary directory.
        environment: The ``E2E_ENVIRONMENT`` value.

    Returns:
        The finished process, the ``$GITHUB_ENV`` file, and the file the stub wrote the
        password it was handed to.
    """
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    seen = tmp_path / "seen"
    stub = bin_dir / "uv"
    stub.write_text(f'#!/usr/bin/env bash\nprintf %s "$E2E_USER_PASSWORD" > "{seen}"\n', encoding="utf-8")
    stub.chmod(stub.stat().st_mode | stat.S_IXUSR)
    github_env = tmp_path / "github_env"
    github_env.touch()
    environ = {
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "E2E_ENVIRONMENT": environment,
        "GITHUB_ENV": str(github_env),
    }
    process = subprocess.run(  # noqa: S603
        [str(WRAPPER)], env=environ, capture_output=True, text=True, check=False, cwd=tmp_path
    )
    return process, github_env, seen


def test_the_wrapper_masks_first_then_passes_and_exports_the_same_fresh_password(tmp_path: Path) -> None:
    """The mask is the first output, and the value set on the user is the value exported."""
    process, github_env, seen = _run_wrapper(tmp_path, "staging")

    assert process.returncode == 0, process.stderr
    password = seen.read_text(encoding="utf-8")
    assert len(password) >= 40
    assert process.stdout.splitlines()[0] == f"::add-mask::{password}"
    assert process.stdout.count(password) == 1
    assert github_env.read_text(encoding="utf-8") == f"{PASSWORD_VARIABLE}={password}\n"


def test_two_wrapper_runs_generate_different_passwords(tmp_path: Path) -> None:
    """No two runs share a value."""
    first_dir, second_dir = tmp_path / "first", tmp_path / "second"
    first_dir.mkdir()
    second_dir.mkdir()

    _, _, first = _run_wrapper(first_dir, "staging")
    _, _, second = _run_wrapper(second_dir, "staging")

    assert first.read_text(encoding="utf-8") != second.read_text(encoding="utf-8")


def test_the_wrapper_refuses_production_before_generating(tmp_path: Path) -> None:
    """Outside staging nothing is generated, masked, set or exported."""
    process, github_env, seen = _run_wrapper(tmp_path, "production")

    assert process.returncode == 1
    assert process.stdout == ""
    assert not seen.exists()
    assert github_env.read_text(encoding="utf-8") == ""


def test_a_plain_http_api_is_refused() -> None:
    """The password is never posted over an unencrypted connection."""
    with pytest.raises(RotationRefusedError, match="https"):
        http_register("http://api.example.com")
