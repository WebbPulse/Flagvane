"""Set the password the run generated on the staging e2e user, so no stored one exists.

The staging ``e2e`` suite signs in as ``E2E_USER_EMAIL``. Its password is not kept anywhere:
``rotate_e2e_user_password.sh`` generates a fresh one every run, masks it, passes it here as
``E2E_USER_PASSWORD``, and hands it to the rest of the job through ``$GITHUB_ENV``. This
module only sets it on the user, and never prints or stores it. Each run's value replaces
the previous one, so a value that leaks stops working at the next run.

A missing user is created through the deployed API's own ``POST /api/auth/register`` with
the new password, so the issuer checks and hashes it. An existing user gets the new password
on its ``password`` credential row the way the reset flow writes it: checked against the
password policy, bcrypt hashed, and put with the row's creation time and attributes kept.
Either way the address is then marked verified on the ``users`` row, because a run cannot
read the inbox.

Staging only. ``E2E_ENVIRONMENT`` must be ``staging`` or it refuses before any call, and the
deploy role holds the users and credentials table grants only in the staging account.

Usage (from backend/, inside the shared e2e suite job, after AWS credentials are set):
    scripts/rotate_e2e_user_password.sh
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from typing import Final, Literal

from webbpulse.identity import (
    PASSWORD_CREDENTIAL_TYPE,
    CredentialRecord,
    CredentialStore,
    DynamoUsersRepository,
    User,
    check_password,
    dynamo_stores,
)
from webbpulse.security import hash_password

ENVIRONMENT_VARIABLE: Final = "E2E_ENVIRONMENT"
API_BASE_URL_VARIABLE: Final = "E2E_API_BASE_URL"
EMAIL_VARIABLE: Final = "E2E_USER_EMAIL"
PASSWORD_VARIABLE: Final = "E2E_USER_PASSWORD"  # noqa: S105
TABLE_PREFIX_VARIABLE: Final = "IDENTITY_TABLE_PREFIX"

ROTATABLE_ENVIRONMENTS: Final = frozenset({"staging"})
REGISTER_PATH: Final = "/api/auth/register"
REQUEST_TIMEOUT_SECONDS: Final = 30.0

Outcome = Literal["created", "rotated"]
Register = Callable[[str, str], int]


class RotationRefusedError(RuntimeError):
    """The environment or the deployed API does not allow the password to be set."""


def set_password(credentials: CredentialStore, user_id: str, password: str) -> None:
    """Replace a user's password credential, keeping the row's creation time and attributes.

    Args:
        credentials: The deployment's identity credential store.
        user_id: The user whose password is set.
        password: The new password, which is only ever stored hashed.
    """
    checked = check_password(password)
    existing = credentials.get(user_id, PASSWORD_CREDENTIAL_TYPE)
    credentials.put(
        CredentialRecord(
            user_id=user_id,
            credential_type=PASSWORD_CREDENTIAL_TYPE,
            secret=hash_password(checked),
            created_at=existing.created_at if existing else "",
            attributes=existing.attributes if existing else {},
        )
    )


def ensure_user(
    users: DynamoUsersRepository[User],
    credentials: CredentialStore,
    register: Register,
    email: str,
    password: str,
) -> Outcome:
    """Make ``password`` the e2e user's password, creating and verifying the user as needed.

    Args:
        users: The repository over the deployment's identity ``users`` table.
        credentials: The deployment's identity credential store.
        register: Posts the address and password to the deployed registration route and
            returns the HTTP status.
        email: The e2e user's address.
        password: The password this run generated.

    Returns:
        ``created`` when the user was registered with the password, and ``rotated`` when an
        existing user had its password replaced.

    Raises:
        RotationRefusedError: When registration did not leave a user behind.
    """
    user = users.get_by_email(email)
    outcome: Outcome = "rotated"
    if user is None:
        status = register(email, password)
        user = users.get_by_email(email)
        if user is None:
            msg = f"Registration answered HTTP {status} and created no user for {email}."
            raise RotationRefusedError(msg)
        outcome = "created"
    else:
        set_password(credentials, user.id, password)
    if not user.email_verified:
        users.update(user.id, email_verified=True)
    return outcome


def http_register(api_base_url: str) -> Register:
    """Build a ``Register`` that posts to the deployed API's registration route.

    Args:
        api_base_url: The API's https base URL, without the ``/api/auth`` mount.

    Returns:
        The callable, which answers the response status for every HTTP outcome.

    Raises:
        RotationRefusedError: When the base URL is not https, so a password is never sent in clear.
    """
    base = api_base_url.strip().rstrip("/")
    if not base.startswith("https://"):
        msg = f"{API_BASE_URL_VARIABLE} must be an https URL."
        raise RotationRefusedError(msg)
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
        RotationRefusedError: When the variable is unset or blank.
    """
    value = environ.get(name, "").strip()
    if not value:
        msg = f"{name} must be set."
        raise RotationRefusedError(msg)
    return value


def run(
    environ: Mapping[str, str],
    register: Register | None = None,
    credentials: CredentialStore | None = None,
) -> Outcome:
    """Check the environment, then make the run's password the e2e user's password.

    Args:
        environ: The variables naming the environment, the API, the user, the password and
            the table prefix.
        register: The registration call, defaulting to the deployed API's route.
        credentials: The credential store, defaulting to the prefix's DynamoDB table.

    Returns:
        What ``ensure_user`` did.

    Raises:
        RotationRefusedError: When the environment is not staging or a variable is missing.
    """
    environment = environ.get(ENVIRONMENT_VARIABLE, "").strip().lower()
    if environment not in ROTATABLE_ENVIRONMENTS:
        msg = f"{ENVIRONMENT_VARIABLE} is {environment!r}; the e2e user's password is set only on staging."
        raise RotationRefusedError(msg)
    email = _required(environ, EMAIL_VARIABLE)
    password = environ.get(PASSWORD_VARIABLE, "")
    if not password:
        msg = f"{PASSWORD_VARIABLE} must be set."
        raise RotationRefusedError(msg)
    prefix = _required(environ, TABLE_PREFIX_VARIABLE)
    resolved_register = register or http_register(_required(environ, API_BASE_URL_VARIABLE))
    resolved_credentials = credentials or dynamo_stores(prefix).require_credentials()
    users: DynamoUsersRepository[User] = DynamoUsersRepository(prefix=prefix)
    return ensure_user(users, resolved_credentials, resolved_register, email, password)


def main() -> int:
    """Set the run's password on the staging e2e user and report what was done, never the password.

    Returns:
        0 on success, 1 when the rotation was refused.
    """
    try:
        outcome = run(os.environ)
    except RotationRefusedError as error:
        print(f"::error::{error}", file=sys.stderr)
        return 1
    print(f"The e2e user has a password generated in this run ({outcome}).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
