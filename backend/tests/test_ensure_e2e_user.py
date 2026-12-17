"""Tests for the staging e2e user seed, run against the real identity routes over moto tables."""

from http import HTTPStatus

import pytest
from fastapi.testclient import TestClient
from webbpulse.identity import DynamoUsersRepository, User

from scripts.ensure_e2e_user import Register, SeedRefusedError, ensure_user, http_register, run
from tests.conftest import IDENTITY_PREFIX

EMAIL = "e2e-user@example.com"
PASSWORD = "generated e2e secret 7f3a9c"  # noqa: S105
OTHER_PASSWORD = "somebody else's password 1"  # noqa: S105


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
    """A complete staging seed environment with some values replaced.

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


def test_a_missing_user_is_registered_verified_and_signs_in(
    identity_client: TestClient, users: DynamoUsersRepository[User], register: Register
) -> None:
    """The first run creates the user through registration and confirms it, so sign-in works."""
    assert ensure_user(users, register, EMAIL, PASSWORD) == "created"

    user = users.get_by_email(EMAIL)
    assert user is not None
    assert user.email_verified
    login = identity_client.post("/api/auth/login", json={"email": EMAIL, "password": PASSWORD})
    assert login.status_code == HTTPStatus.OK, login.text


def test_an_existing_verified_user_is_left_alone(
    identity_client: TestClient, users: DynamoUsersRepository[User], register: Register, calls: list[str]
) -> None:
    """A second run neither registers nor changes the password the user already has."""
    ensure_user(users, register, EMAIL, PASSWORD)
    calls.clear()

    assert ensure_user(users, register, EMAIL, OTHER_PASSWORD) == "existing"

    assert calls == []
    login = identity_client.post("/api/auth/login", json={"email": EMAIL, "password": PASSWORD})
    assert login.status_code == HTTPStatus.OK, login.text


def test_an_unverified_user_left_by_an_interrupted_run_is_verified_without_registering(
    identity_client: TestClient, users: DynamoUsersRepository[User], register: Register, calls: list[str]
) -> None:
    """A run that registered and stopped before verifying is finished by the next one."""
    identity_client.post("/api/auth/register", json={"email": EMAIL, "password": PASSWORD})

    assert ensure_user(users, register, EMAIL, PASSWORD) == "verified"

    assert calls == []
    user = users.get_by_email(EMAIL)
    assert user is not None
    assert user.email_verified


def test_a_registration_that_creates_nobody_is_refused(users: DynamoUsersRepository[User]) -> None:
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

    with pytest.raises(SeedRefusedError, match="HTTP 403") as caught:
        ensure_user(users, rejected, EMAIL, PASSWORD)

    assert PASSWORD not in str(caught.value)


@pytest.mark.parametrize("environment", ["production", "prod", "", "test"])
def test_every_environment_but_staging_is_refused_before_any_call(environment: str, calls: list[str]) -> None:
    """Production and anything unnamed refuse before touching the API or the table."""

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

    with pytest.raises(SeedRefusedError, match="only on staging"):
        run(_environ(E2E_ENVIRONMENT=environment), unreachable)

    assert calls == []


@pytest.mark.parametrize("missing", ["E2E_USER_EMAIL", "E2E_USER_PASSWORD", "IDENTITY_TABLE_PREFIX"])
def test_a_missing_variable_is_refused(missing: str) -> None:
    """Every variable the seed needs must be present."""
    with pytest.raises(SeedRefusedError, match=missing):
        run(_environ(**{missing: ""}), lambda _email, _password: HTTPStatus.OK)


def test_run_seeds_staging_through_the_given_registration(
    users: DynamoUsersRepository[User], register: Register
) -> None:
    """A complete staging environment creates the user in the prefixed table."""
    assert run(_environ(), register) == "created"
    assert users.get_by_email(EMAIL) is not None


def test_a_plain_http_api_is_refused() -> None:
    """The password is never posted over an unencrypted connection."""
    with pytest.raises(SeedRefusedError, match="https"):
        http_register("http://api.example.com")
