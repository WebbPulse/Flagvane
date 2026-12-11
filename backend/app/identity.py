"""The console's sign-in: the `webbpulse.identity` issuer, mounted on the Flagvane API.

The router carries the issuer's own path (``/api/auth``), so it is mounted with no prefix.
Every issuer setting arrives through an ``IDENTITY_*`` variable, and the signing client follows
the package's ``IDENTITY_SIGNER`` switch, so a local stack signs in process and a deployed one
signs with KMS.
"""

from typing import Final

from fastapi import APIRouter
from webbpulse.identity import (
    DynamoUsersHooks,
    IdentitySettings,
    User,
    build_dynamo_router,
)

from app.config import Settings

IDENTITY_SERVICE: Final = "flagvane-identity"
"""The service name the identity routes report."""

IDENTITY_ROUTER_VERSION: Final = "1.0.0"
"""The version the identity routes report."""


def build_identity_settings() -> IdentitySettings:
    """Read the issuer's settings from the ``IDENTITY_*`` environment.

    Returns:
        The issuer settings.

    Raises:
        pydantic.ValidationError: When a required ``IDENTITY_*`` variable is missing or malformed.
    """
    return IdentitySettings()  # pyright: ignore[reportCallIssue]


def build_identity_router(
    settings: Settings,
    identity_settings: IdentitySettings | None = None,
) -> APIRouter:
    """Build the identity router over this deployment's identity tables.

    Args:
        settings: The application settings naming the identity table prefix.
        identity_settings: The issuer settings, defaulting to the ``IDENTITY_*`` environment.

    Returns:
        The router, to be mounted with no prefix of its own.

    Raises:
        pydantic.ValidationError: When the issuer settings are read and the environment is incomplete.
    """
    resolved_settings = identity_settings or build_identity_settings()
    prefix = settings.identity_table_prefix
    hooks: DynamoUsersHooks[User] = DynamoUsersHooks(prefix=prefix)
    return build_dynamo_router(
        resolved_settings,
        hooks,
        prefix=prefix,
        service=IDENTITY_SERVICE,
        version=IDENTITY_ROUTER_VERSION,
    )
