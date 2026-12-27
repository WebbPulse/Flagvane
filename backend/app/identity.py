"""The console's sign-in: the `webbpulse.identity` issuer, mounted on the Flagvane API.

The router carries the issuer's own path (``/api/auth``), so it is mounted with no prefix.
Every issuer setting arrives through an ``IDENTITY_*`` variable, and the signing client follows
the package's ``IDENTITY_SIGNER`` switch, so a local stack signs in process and a deployed one
signs with KMS.

With ``IDENTITY_DEVICE_GRANT_ENABLED`` on, the issuer also mounts the OAuth device grant that
``flagvane login`` signs in through, over the ``device-codes`` and ``device-grants`` tables.

With ``IDENTITY_EMAIL_FROM`` set, the issuer mails verification and reset links through SES and
mounts the email routes; without it, neither happens.
"""

from collections.abc import Callable
from functools import cached_property
from typing import Final

import boto3
from fastapi import APIRouter
from webbpulse.identity import (
    DeviceGrantStores,
    DynamoUsersHooks,
    IdentitySettings,
    User,
    build_dynamo_router,
    dynamo_device_grant_stores,
)
from webbpulse.identity.email import EmailSender, build_email_sender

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


class LazySesClient:
    """An SES v2 client built on the first send, so a cold start that mails nothing never loads it."""

    @cached_property
    def _send_email(self) -> Callable[..., object]:
        """The bound ``SendEmail`` call of a boto3 SES v2 client."""
        return boto3.client("sesv2").send_email

    def send_email(self, **kwargs: object) -> object:
        """Send one message through SES v2.

        Args:
            **kwargs: The ``SendEmail`` parameters.

        Returns:
            The ``SendEmail`` response.
        """
        return self._send_email(**kwargs)


def build_identity_email_sender(identity_settings: IdentitySettings) -> EmailSender | None:
    """Build what sends the issuer's verification, reset and notice mail.

    Args:
        identity_settings: The issuer settings naming the from address and the SES configuration set.

    Returns:
        The sender, or ``None`` when no from address is configured, as on a local stack.
    """
    return build_email_sender(identity_settings, client=LazySesClient())


def verified_email_lookup(settings: Settings) -> Callable[[str], str | None]:
    """Build the lookup of a user's verified address in this deployment's users table.

    The address is read from the row rather than the access token, which carries none, so a
    changed or disabled account counts at once.

    Args:
        settings: The application settings naming the identity table prefix and the switch.

    Returns:
        A function from a user id to their address, or to ``None`` for an unknown, disabled or
        unverified user and for everyone while the identity routes are off.
    """
    if not settings.identity_enabled:
        return lambda _user_id: None
    hooks: DynamoUsersHooks[User] = DynamoUsersHooks(prefix=settings.identity_table_prefix)

    def lookup(user_id: str) -> str | None:
        """Read one user's verified address.

        Args:
            user_id: The user's id.

        Returns:
            The address, or ``None`` when there is no usable one.
        """
        user = hooks.load_user_by_id(user_id)
        if user is None or user.get("disabled") or user.get("email_verified") is not True:
            return None
        email = user.get("email")
        return email if isinstance(email, str) and email else None

    return lookup


def build_device_grant_stores(settings: Settings) -> DeviceGrantStores | None:
    """Build the device grant's stores over this deployment's identity tables.

    Args:
        settings: The application settings naming the identity table prefix and the switches.

    Returns:
        The stores over the ``device-codes`` and ``device-grants`` tables, or ``None`` while the
        identity routes or device login are off.
    """
    if not (settings.identity_enabled and settings.identity_device_grant_enabled):
        return None
    return dynamo_device_grant_stores(settings.identity_table_prefix)


def build_identity_router(
    settings: Settings,
    identity_settings: IdentitySettings | None = None,
    device_grant_stores: DeviceGrantStores | None = None,
    email_sender: EmailSender | None = None,
) -> APIRouter:
    """Build the identity router over this deployment's identity tables.

    Args:
        settings: The application settings naming the identity table prefix.
        identity_settings: The issuer settings, defaulting to the ``IDENTITY_*`` environment.
        device_grant_stores: The device grant's stores, required when the issuer settings turn
            the device grant on and ignored otherwise.
        email_sender: What sends the issuer's mail, defaulting to SES from the issuer settings'
            from address. With neither, no mail is sent and the email routes are not mounted.

    Returns:
        The router, to be mounted with no prefix of its own.

    Raises:
        pydantic.ValidationError: When the issuer settings are read and the environment is incomplete.
        ValueError: When the device grant is on and no stores were given.
        webbpulse.identity.DeviceGrantKeyMissing: When the device grant is on and no master key
            can be resolved from ``IDENTITY_TOTP_MASTER_KEY`` or the app secret.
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
        device_grant_stores=device_grant_stores,
        email_sender=email_sender or build_identity_email_sender(resolved_settings),
    )
