"""Tests for where the CLI's access token and endpoint come from."""

import pytest
from webbpulse.device_login import DeviceLoginError

from flagvane_cli import auth
from flagvane_cli.auth import Endpoint, resolve_endpoint, token_provider
from flagvane_cli.errors import FlagvaneError

ENDPOINT = Endpoint(api_url="https://api.flagvane.test", issuer="https://api.flagvane.test/api/auth")


def test_endpoint_from_flag_beats_environment() -> None:
    """``--api-url`` wins over FLAGVANE_API_URL, and the issuer defaults under it."""
    endpoint = resolve_endpoint("https://flag.example/", {"FLAGVANE_API_URL": "https://env.example"})

    assert endpoint == Endpoint(api_url="https://flag.example", issuer="https://flag.example/api/auth")


def test_endpoint_issuer_override() -> None:
    """FLAGVANE_ISSUER overrides the default issuer."""
    endpoint = resolve_endpoint(
        None, {"FLAGVANE_API_URL": "https://env.example", "FLAGVANE_ISSUER": "https://id.example/"}
    )

    assert endpoint.issuer == "https://id.example"


def test_endpoint_required() -> None:
    """No URL at all fails with a hint naming the variable."""
    with pytest.raises(FlagvaneError) as caught:
        resolve_endpoint(None, {})

    assert "FLAGVANE_API_URL" in caught.value.hint


def test_explicit_token_skips_device_login(monkeypatch: pytest.MonkeyPatch) -> None:
    """FLAGVANE_TOKEN is used as is, and the keyring is never touched."""

    def forbidden(_endpoint: Endpoint) -> None:
        """Fail if the device login is built.

        Args:
            _endpoint: The endpoint.

        Raises:
            AssertionError: Always.
        """
        raise AssertionError

    monkeypatch.setattr(auth, "device_login", forbidden)

    assert token_provider(ENDPOINT, {"FLAGVANE_TOKEN": " ci-token "})() == "ci-token"


class _SignedOut:
    """A device login with no stored session."""

    def access_token(self) -> str:
        """Fail like the shared client does when nobody signed in.

        Raises:
            DeviceLoginError: Always.
        """
        msg = "not signed in; run login first"
        raise DeviceLoginError(msg)


def test_missing_login_hints_at_login(monkeypatch: pytest.MonkeyPatch) -> None:
    """With no session the error says to run ``flagvane login``."""
    monkeypatch.setattr(auth, "device_login", lambda _endpoint: _SignedOut())

    with pytest.raises(FlagvaneError) as caught:
        token_provider(ENDPOINT, {})()

    assert "not signed in" in caught.value.message
    assert "flagvane login" in caught.value.hint


def test_plain_http_issuer_is_refused() -> None:
    """The shared client refuses to send tokens to a plain-http issuer, and the error says why."""
    with pytest.raises(FlagvaneError) as caught:
        auth.device_login(Endpoint(api_url="http://api.example", issuer="http://api.example/api/auth"))

    assert "https" in caught.value.hint
