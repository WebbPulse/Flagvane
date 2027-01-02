"""The console session journey skips production only, and fails any other run that has no user for it."""

import base64
import json
from dataclasses import replace

import pytest
from webbpulse.e2e import E2EEnvironment

from e2e.console.session_page import TokenAnswer, without_subject
from e2e.console.session_user import missing_session_user, session_journey_skips


def _environment(name: str, *, read_only: bool, signed_in: bool = False) -> E2EEnvironment:
    """A run's environment.

    Args:
        name: The environment's name.
        read_only: Whether the run is read-only.
        signed_in: Whether a read-only run opted in to signing in.

    Returns:
        The environment.
    """
    environment = E2EEnvironment(
        environment=name,
        api_base_url="https://api.example.test",
        web_base_url="https://example.test",
        aws_region="us-west-2",
        api_id="api",
        access_log_group="logs",
        user_email="",
        user_password="",
        run_id="1-1",
    )
    return replace(environment, read_only=read_only, read_only_signed_in=signed_in)


def _token(claims: dict[str, object]) -> str:
    """An unsigned token carrying the given claims."""
    payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).rstrip(b"=").decode()
    return f"header.{payload}.signature"


@pytest.mark.parametrize(("name", "skips"), [("production", True), ("staging", False), ("local", False)])
def test_only_production_skips_the_journey(name: str, skips: bool) -> None:  # noqa: FBT001
    """Production signs in as nobody; every other run has to run the journey."""
    assert session_journey_skips(_environment(name, read_only=True)) is skips


@pytest.mark.parametrize(
    ("environment", "ephemeral", "acceptable"),
    [
        (_environment("staging", read_only=False), True, True),
        (_environment("staging", read_only=False), False, False),
        (_environment("staging", read_only=True), False, False),
        (_environment("staging", read_only=True, signed_in=True), False, False),
        (_environment("local", read_only=True, signed_in=True), False, True),
        (_environment("local", read_only=True), False, False),
    ],
    ids=[
        "staging with its own user",
        "staging fallen back to the durable user",
        "staging signing in as nobody",
        "staging read-only as the durable user",
        "local with its seeded user",
        "local signing in as nobody",
    ],
)
def test_a_run_without_its_own_user_is_refused(
    environment: E2EEnvironment,
    ephemeral: bool,  # noqa: FBT001
    acceptable: bool,  # noqa: FBT001
) -> None:
    """Only a user minted for the run, or the local stack's seeded one, will do."""
    assert (missing_session_user(environment, ephemeral=ephemeral) == "") is acceptable


def test_the_refusal_case_removes_the_subject_and_nothing_else() -> None:
    """The altered token keeps every other claim, so the missing account is what gets it refused."""
    issued = _token({"sub": "user-1", "aud": "api"})

    altered = without_subject(issued)

    assert TokenAnswer(access_token=issued, expires_in=900).subject == "user-1"
    assert TokenAnswer(access_token=altered, expires_in=900).subject == ""
    assert altered == _token({"aud": "api"})


def test_a_malformed_answer_never_reports_its_token() -> None:
    """A validation failure names the field and not the value."""
    with pytest.raises(ValueError, match="expires_in") as refused:
        TokenAnswer.model_validate({"access_token": "secret-token", "expires_in": "soon"})

    assert "secret-token" not in str(refused.value)
    assert "secret-token" not in repr(TokenAnswer(access_token="secret-token", expires_in=1))  # noqa: S106
