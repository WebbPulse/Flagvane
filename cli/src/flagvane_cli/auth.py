"""Where the CLI's access token comes from: FLAGVANE_TOKEN, or a device login kept in the OS keyring.

The device login is the shared `webbpulse.device_login` client. It prints a URL and a code,
waits for the person to approve in a browser, and keeps the access and refresh tokens in the
OS keyring, refusing a plaintext backend. No token is ever written to a file, stdout or a log.
"""

import os
from collections.abc import Mapping
from dataclasses import dataclass
from typing import IO, Final

from webbpulse.device_login import DeviceLoginClient, DeviceLoginError

from flagvane_cli.client import TokenProvider
from flagvane_cli.errors import FlagvaneError

DEVICE_CLIENT_ID: Final = "flagvane-cli"
"""The client id the Flagvane issuer knows the CLI by."""

KEYRING_SERVICE: Final = "flagvane-cli"
"""The keyring service the CLI's device login is stored under."""

API_URL_ENV: Final = "FLAGVANE_API_URL"
"""Names the API's base URL."""

ISSUER_ENV: Final = "FLAGVANE_ISSUER"
"""Overrides the identity issuer, which defaults to ``<api url>/api/auth``."""

TOKEN_ENV: Final = "FLAGVANE_TOKEN"  # noqa: S105
"""A current access token to use instead of the device login, for CI. Never stored."""

ORG_ENV: Final = "FLAGVANE_ORG"
"""The org to act in, by id or slug."""

ISSUER_PATH: Final = "/api/auth"
"""Where the Flagvane API serves its identity issuer."""


@dataclass(frozen=True, slots=True)
class Endpoint:
    """The API and issuer one invocation talks to.

    Attributes:
        api_url: The API's base URL, without a trailing slash.
        issuer: The identity issuer the device login signs in to.
    """

    api_url: str
    issuer: str


def resolve_endpoint(api_url: str | None, environ: Mapping[str, str]) -> Endpoint:
    """The API and issuer, from the flag or the environment.

    Args:
        api_url: ``--api-url``, if given.
        environ: The process environment.

    Returns:
        The endpoint.

    Raises:
        FlagvaneError: When no API URL is given.
    """
    resolved = (api_url or environ.get(API_URL_ENV, "")).strip().rstrip("/")
    if not resolved:
        msg = "No Flagvane API URL is set."
        raise FlagvaneError(msg, f"Pass --api-url or set {API_URL_ENV}, such as https://api.flagvane.example.")
    issuer = environ.get(ISSUER_ENV, "").strip().rstrip("/") or f"{resolved}{ISSUER_PATH}"
    return Endpoint(api_url=resolved, issuer=issuer)


def device_login(endpoint: Endpoint, *, out: IO[str] | None = None) -> DeviceLoginClient:
    """The device login client for an endpoint.

    Args:
        endpoint: The API and issuer.
        out: Where the login prints its URL and code, stderr by default.

    Returns:
        The client. It makes no request until used.

    Raises:
        FlagvaneError: When the issuer is not one tokens may travel to.
    """
    try:
        return DeviceLoginClient(endpoint.issuer, DEVICE_CLIENT_ID, service=KEYRING_SERVICE, out=out)
    except DeviceLoginError as exc:
        raise FlagvaneError(str(exc), f"Check {API_URL_ENV} and {ISSUER_ENV}; the issuer must be https.") from exc


def token_provider(endpoint: Endpoint, environ: Mapping[str, str]) -> TokenProvider:
    """Where each request's access token comes from.

    Args:
        endpoint: The API and issuer.
        environ: The process environment.

    Returns:
        A provider answering FLAGVANE_TOKEN when it is set, else the device login's current
        access token, refreshed when it is about to expire.
    """
    explicit = environ.get(TOKEN_ENV, "").strip()
    if explicit:
        return lambda: explicit
    client = device_login(endpoint)

    def current() -> str:
        """A current access token from the device login.

        Returns:
            The token.

        Raises:
            FlagvaneError: When there is no login or it can no longer be refreshed.
        """
        try:
            return client.access_token()
        except DeviceLoginError as exc:
            raise FlagvaneError(str(exc), f"Run `flagvane login`, or set {TOKEN_ENV} in CI.") from exc

    return current


def environment() -> Mapping[str, str]:
    """The process environment.

    Returns:
        A snapshot of it.
    """
    return dict(os.environ)
