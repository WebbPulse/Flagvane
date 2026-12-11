"""Tests for the ``flagvane`` command line."""

import io
import json
from collections.abc import Mapping

import pytest

from flagvane_cli.auth import Endpoint
from flagvane_cli.cli import EXIT_FAILED, EXIT_OK, EXIT_USAGE, Io, main
from flagvane_cli.client import FlagvaneApi
from tests.fakes import BASE_URL, FakeFlagvane

ENVIRON: Mapping[str, str] = {"FLAGVANE_API_URL": BASE_URL}
"""An environment naming the fake API."""


class Run:
    """One invocation's exit code and output."""

    def __init__(self, fake: FakeFlagvane, *argv: str, environ: Mapping[str, str] = ENVIRON) -> None:
        """Run the command against a fake API.

        Args:
            fake: The fake API.
            *argv: The arguments.
            environ: The environment.
        """
        self.stdout = io.StringIO()
        self.stderr = io.StringIO()

        def factory(endpoint: Endpoint, _environ: Mapping[str, str]) -> FlagvaneApi:
            """The fake API's client, checking the endpoint it was asked for.

            Args:
                endpoint: The resolved endpoint.
                _environ: The environment.

            Returns:
                The client.
            """
            assert endpoint.api_url == BASE_URL
            return fake.api()

        self.code = main(
            list(argv), io=Io(stdout=self.stdout, stderr=self.stderr, environ=environ), api_factory=factory
        )

    def json(self) -> object:
        """The decoded stdout.

        Returns:
            The JSON printed.
        """
        return json.loads(self.stdout.getvalue())


def test_flags_list_json() -> None:
    """``--json`` prints the page as the API returned it."""
    run = Run(FakeFlagvane(), "flags", "list", "web", "--json")

    assert run.code == EXIT_OK
    page = run.json()
    assert isinstance(page, dict)
    assert [item["key"] for item in page["items"]] == ["checkout"]


def test_flags_list_human() -> None:
    """Without ``--json`` a list prints one line per item."""
    run = Run(FakeFlagvane(), "flags", "list", "web")

    assert run.code == EXIT_OK
    assert run.stdout.getvalue() == "checkout\tCheckout\n"


def test_orgs_list_shows_role() -> None:
    """``orgs list`` names each org and the caller's role."""
    run = Run(FakeFlagvane(), "orgs", "list")

    assert run.stdout.getvalue() == "acme\tAcme [owner]\n"


def test_create_with_variations() -> None:
    """Each ``--variation`` is decoded as JSON, in order."""
    fake = FakeFlagvane()

    run = Run(
        fake,
        "flags",
        "create",
        "web",
        "theme",
        "--name",
        "Theme",
        "--kind",
        "string",
        "--variation",
        '"light"',
        "--variation",
        '"dark"',
        "--tag",
        "ui",
        "--json",
    )

    assert run.code == EXIT_OK
    assert fake.flags["theme"]["variations"] == [{"value": "light"}, {"value": "dark"}]
    assert fake.flags["theme"]["tags"] == ["ui"]


def test_rollout_and_toggle_and_evaluate() -> None:
    """Rollout, toggle and evaluate round-trip through the API."""
    fake = FakeFlagvane()

    assert Run(fake, "flags", "rollout", "web", "checkout", "production", "30").code == EXIT_OK
    assert Run(fake, "flags", "toggle", "web", "checkout", "production", "--on").code == EXIT_OK
    run = Run(
        fake, "flags", "evaluate", "web", "checkout", "production", "--context", '{"targetingKey": "u"}', "--json"
    )

    config = fake.config("checkout", "production")
    assert config["on"] is True
    assert config["version"] == len([write for write in fake.writes() if write.method == "PUT"])
    result = run.json()
    assert isinstance(result, dict)
    assert result["value"] is True


@pytest.mark.parametrize("action", ["update", "archive", "restore", "get"])
def test_flag_definition_commands(action: str) -> None:
    """Get, update, archive and restore each reach the API."""
    fake = FakeFlagvane()
    extra = ["--name", "New"] if action == "update" else []

    run = Run(fake, "flags", action, "web", "checkout", *extra, "--json")

    assert run.code == EXIT_OK
    assert fake.requests[-1].url.path.startswith("/v1/orgs/org_1/projects/web/flags/checkout")


@pytest.mark.parametrize(
    ("argv", "hint"),
    [
        (["flags", "rollout", "web", "checkout", "production", "150"], "Fix the percentage"),
        (["flags", "rollout", "web", "checkout", "production", "lots"], "Give a number from 0 to 100"),
        (["flags", "get", "web", "bad key"], "Fix the flag key"),
        (["flags", "evaluate", "web", "checkout", "production", "--context", "{"], "Quote --context"),
        (["flags", "evaluate", "web", "checkout", "production", "--context", "[]"], "Fix --context"),
        (["flags", "update", "web", "checkout"], "Name at least one field"),
        (["projects", "list", "--limit", "0"], "Fix --limit"),
        (["flags", "create", "web", "beta", "--name", "Beta", "--tag", "no spaces"], "Fix --tag"),
    ],
)
def test_invalid_input_fails_before_any_write(argv: list[str], hint: str) -> None:
    """Invalid input exits 1 with an error and a hint, and changes nothing."""
    fake = FakeFlagvane()

    run = Run(fake, *argv)

    assert run.code == EXIT_FAILED
    assert run.stderr.getvalue().startswith("error: ")
    assert f"hint: {hint}" in run.stderr.getvalue()
    assert fake.writes() == []


def test_api_error_prints_message_and_hint() -> None:
    """An API refusal prints the API's message and its hint."""
    run = Run(FakeFlagvane(), "flags", "get", "web", "missing")

    assert run.code == EXIT_FAILED
    assert "error: Flag 'missing' was not found." in run.stderr.getvalue()
    assert "hint: Check the org" in run.stderr.getvalue()


def test_missing_api_url() -> None:
    """With no API URL the command says how to set one."""
    run = Run(FakeFlagvane(), "flags", "list", "web", environ={})

    assert run.code == EXIT_FAILED
    assert "FLAGVANE_API_URL" in run.stderr.getvalue()


@pytest.mark.parametrize(
    "argv",
    [[], ["flags"], ["flags", "toggle", "web", "checkout", "production"], ["flags", "create", "web", "beta"]],
)
def test_usage_errors_exit_2(argv: list[str]) -> None:
    """A command line that does not parse exits 2 with a usage message."""
    run = Run(FakeFlagvane(), *argv)

    assert run.code == EXIT_USAGE
    assert run.stderr.getvalue().startswith("flagvane")


def test_org_from_environment() -> None:
    """FLAGVANE_ORG picks the org when the caller is in several."""
    fake = FakeFlagvane()
    fake.memberships.append({"org_id": "org_2", "slug": "beta", "name": "Beta", "role": "viewer"})

    run = Run(fake, "flags", "list", "web", environ={**ENVIRON, "FLAGVANE_ORG": "beta"})

    assert run.code == EXIT_OK
    assert fake.requests[-1].url.path.startswith("/v1/orgs/org_2/")
