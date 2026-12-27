"""The console's flag toggle journey on staging: create a flag, switch it on, archive it.

The run's user signs in through the real console form, creates a boolean flag in a throwaway
org's project, switches it on in the project's environment, which the console treats as production and so
confirms in a dialog first, and reads the API back to prove
the switch reached the flag's configuration, then archives the flag and checks the API and
the list agree. axe audits every page the journey shows against WCAG 2.2 AA, and the
violations of all of them are reported together at the end.

The journey writes, so production's read-only run skips it. It is report-only until
calibrated on CI: a failure is recorded as XFAIL and does not fail the run.
"""

import secrets
from http import HTTPStatus
from typing import Final

import pytest
from playwright.sync_api import expect
from pydantic import BaseModel
from webbpulse.e2e.client import E2EClient

from e2e.console.accessibility import Violation, audit, describe
from e2e.console.conftest import ConsoleProject
from e2e.console.flag_list_page import FlagListPage
from e2e.console.sign_in_page import SignInPage

REPORT_ONLY: Final = pytest.mark.xfail(
    reason="FLAG-136 console journeys are report-only until calibrated on CI.",
    strict=False,
)

pytestmark = [pytest.mark.e2e_writes, REPORT_ONLY]


class _FlagEnvironment(BaseModel):
    """The part of a flag's environment configuration the journey reads back."""

    on: bool


class _Flag(BaseModel):
    """The part of a flag the journey reads back."""

    archived: bool


def _flag_path(project: ConsoleProject, flag_key: str) -> str:
    """The API path of a flag in the journey's project.

    Args:
        project: The journey's project.
        flag_key: The flag's key.

    Returns:
        The path.
    """
    return f"/v1/orgs/{project.org_id}/projects/{project.project_key}/flags/{flag_key}"


def _read_flag_environment(api: E2EClient, project: ConsoleProject, flag_key: str) -> _FlagEnvironment:
    """Read a flag's configuration in the project's environment through the API.

    Args:
        api: The signed-in API client.
        project: The journey's project.
        flag_key: The flag's key.

    Returns:
        The configuration.
    """
    path = f"{_flag_path(project, flag_key)}/environments/{project.environment_key}"
    response = api.request("GET", path)
    if response.status_code != HTTPStatus.OK:
        pytest.fail(f"GET {path} answered {response.status_code}")
    return _FlagEnvironment.model_validate_json(response.text)


def _read_flag(api: E2EClient, project: ConsoleProject, flag_key: str) -> _Flag:
    """Read a flag through the API.

    Args:
        api: The signed-in API client.
        project: The journey's project.
        flag_key: The flag's key.

    Returns:
        The flag.
    """
    path = _flag_path(project, flag_key)
    response = api.request("GET", path)
    if response.status_code != HTTPStatus.OK:
        pytest.fail(f"GET {path} answered {response.status_code}")
    return _Flag.model_validate_json(response.text)


def test_a_flag_created_in_the_console_switches_on_and_archives(
    sign_in_page: SignInPage, console_project: ConsoleProject, console_api: E2EClient
) -> None:
    """A flag created through the console switches on in the API's view and leaves the list when archived.

    Args:
        sign_in_page: The sign-in page of a fresh signed-out page.
        console_project: The project to work in.
        console_api: The signed-in API client.
    """
    page = sign_in_page.page
    flag_key = f"toggle-{secrets.token_hex(4)}"
    flag_name = f"Toggle {flag_key}"
    environment = console_project.environment_name
    violations: list[Violation] = []

    sign_in_page.open()
    violations.extend(audit(page, "sign_in"))
    sign_in_page.sign_in()

    flags = FlagListPage(page, console_project.org_id, console_project.project_key).open()
    violations.extend(audit(page, "flag_list"))

    create = flags.start_new_flag()
    violations.extend(audit(page, "flag_create"))
    create.create_boolean_flag(flag_key, flag_name)

    flags.wait_until_ready()
    expect(flags.switch(flag_name, environment)).to_be_enabled()
    flags.turn_on(flag_name, environment, production=console_project.production)
    if not _read_flag_environment(console_api, console_project, flag_key).on:
        pytest.fail(f"The console showed {flag_key} on in {environment}, but the API reads it as off.")
    violations.extend(audit(page, "flag_list_with_flag"))

    edit = flags.open_flag(flag_name, flag_key)
    violations.extend(audit(page, "flag_edit"))
    edit.archive()

    flags.wait_until_ready()
    expect(flags.flag_link(flag_name)).to_have_count(0)
    if not _read_flag(console_api, console_project, flag_key).archived:
        pytest.fail(f"The console archived {flag_key}, but the API reads it as not archived.")

    if violations:
        pytest.fail(describe(violations))
