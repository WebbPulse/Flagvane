"""Make sure the staging e2e user exists, so its password never has to be known by anyone.

The staging ``e2e`` suite signs in as ``E2E_USER_EMAIL`` with ``E2E_USER_PASSWORD``, a
generated Environment secret nobody reads. This creates that user from the secret the first
time a run finds it missing, and leaves an existing user alone.

The account is created through the deployed API's own ``POST /api/auth/register``, so the
password is checked and hashed by the issuer itself and its credential row is written by the
identity service, never by CI. Registration leaves the address unconfirmed, and the inbox
cannot be read by a run, so the script then sets ``email_verified`` on the ``users`` row, the
same step the identity tests take. That is the only table write it makes.

Staging only. ``E2E_ENVIRONMENT`` must be ``staging`` or it refuses before any call, and the
deploy role holds the users table grant only in the staging account.

Usage (from backend/):
    python scripts/ensure_e2e_user.py
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from typing import Final, Literal

from webbpulse.identity import DynamoUsersRepository, User

ENVIRONMENT_VARIABLE: Final = "E2E_ENVIRONMENT"
API_BASE_URL_VARIABLE: Final = "E2E_API_BASE_URL"
EMAIL_VARIABLE: Final = "E2E_USER_EMAIL"
PASSWORD_VARIABLE: Final = "E2E_USER_PASSWORD"  # noqa: S105
TABLE_PREFIX_VARIABLE: Final = "IDENTITY_TABLE_PREFIX"

SEEDABLE_ENVIRONMENTS: Final = frozenset({"staging"})
REGISTER_PATH: Final = "/api/auth/register"
REQUEST_TIMEOUT_SECONDS: Final = 30.0

Outcome = Literal["existing", "verified", "created"]
Register = Callable[[str, str], int]


class SeedRefusedError(RuntimeError):
    """The environment or the deployed API does not allow the user to be seeded."""


def ensure_user(users: DynamoUsersRepository[User], register: Register, email: str, password: str) -> Outcome:
    """Create and verify the e2e user when it is missing, and do nothing when it is there.

    A verified user is left exactly as it is, password included. An unverified one is what a
    run that registered and then stopped leaves behind, so it is verified and not re-registered.

    Args:
        users: The repository over the deployment's identity ``users`` table.
        register: Posts the address and password to the deployed registration route and
            returns the HTTP status.
        email: The e2e user's address.
        password: The e2e user's password, which is sent only to ``register``.

    Returns:
        ``existing`` when a verified user was already there, ``verified`` when an unverified
        one was confirmed, and ``created`` when the user was registered and confirmed.

    Raises:
        SeedRefusedError: When registration did not leave a user behind.
    """
    user = users.get_by_email(email)
    if user is not None and user.email_verified:
        return "existing"
    outcome: Outcome = "verified"
    if user is None:
        status = register(email, password)
        user = users.get_by_email(email)
        if user is None:
            msg = f"Registration answered HTTP {status} and created no user for {email}."
            raise SeedRefusedError(msg)
        outcome = "created"
    users.update(user.id, email_verified=True)
    return outcome


def http_register(api_base_url: str) -> Register:
    """Build a ``Register`` that posts to the deployed API's registration route.

    Args:
        api_base_url: The API's https base URL, without the ``/api/auth`` mount.

    Returns:
        The callable, which answers the response status for every HTTP outcome.

    Raises:
        SeedRefusedError: When the base URL is not https, so a password is never sent in clear.
    """
    base = api_base_url.strip().rstrip("/")
    if not base.startswith("https://"):
        msg = f"{API_BASE_URL_VARIABLE} must be an https URL."
        raise SeedRefusedError(msg)
    url = f"{base}{REGISTER_PATH}"

    def register(email: str, password: str) -> int:
        """Post one registration and return its HTTP status.

        Args:
            email: The address to register.
            password: The password to register it with.

        Returns:
            The response status, an error status included.
        """
        body = json.dumps({"email": email, "password": password}).encode()
        request = urllib.request.Request(  # noqa: S310
            url, data=body, method="POST", headers={"Content-Type": "application/json"}
        )
        try:
            with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:  # noqa: S310  # nosec B310
                return int(response.status)
        except urllib.error.HTTPError as error:
            return error.code

    return register


def _required(environ: Mapping[str, str], name: str) -> str:
    """Read one required variable.

    Args:
        environ: The environment to read.
        name: The variable's name.

    Returns:
        The value, stripped.

    Raises:
        SeedRefusedError: When the variable is unset or blank.
    """
    value = environ.get(name, "").strip()
    if not value:
        msg = f"{name} must be set."
        raise SeedRefusedError(msg)
    return value


def run(environ: Mapping[str, str], register: Register | None = None) -> Outcome:
    """Check the environment, then ensure the user exists.

    Args:
        environ: The variables naming the environment, the API, the user and the table prefix.
        register: The registration call, defaulting to the deployed API's route.

    Returns:
        What ``ensure_user`` did.

    Raises:
        SeedRefusedError: When the environment is not seedable or a variable is missing.
    """
    environment = environ.get(ENVIRONMENT_VARIABLE, "").strip().lower()
    if environment not in SEEDABLE_ENVIRONMENTS:
        msg = f"{ENVIRONMENT_VARIABLE} is {environment!r}; the e2e user is seeded only on staging."
        raise SeedRefusedError(msg)
    email = _required(environ, EMAIL_VARIABLE)
    password = environ.get(PASSWORD_VARIABLE, "")
    if not password:
        msg = f"{PASSWORD_VARIABLE} must be set."
        raise SeedRefusedError(msg)
    prefix = _required(environ, TABLE_PREFIX_VARIABLE)
    resolved = register or http_register(_required(environ, API_BASE_URL_VARIABLE))
    users: DynamoUsersRepository[User] = DynamoUsersRepository(prefix=prefix)
    return ensure_user(users, resolved, email, password)


def main() -> int:
    """Ensure the staging e2e user exists and report what was done, never the password.

    Returns:
        0 on success, 1 when seeding was refused.
    """
    try:
        outcome = run(os.environ)
    except SeedRefusedError as error:
        print(f"::error::{error}", file=sys.stderr)
        return 1
    print(f"The e2e user is ready ({outcome}).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
