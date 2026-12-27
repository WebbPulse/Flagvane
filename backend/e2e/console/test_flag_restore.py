"""The console's flag restore journey on staging: archive a flag, restore it, find it back in the list.

The flag is created through the API, then archived from its edit page and restored from the
archived flags page in the real console. The API is read back after each step. axe audits the
archived flags page against WCAG 2.2 AA, with the flag listed and after it is restored.

The journey writes, so production's read-only run skips it. A failure fails the run, and
leaves a screenshot of the page in the run's temporary browser artifacts directory.
"""

import secrets
from http import HTTPStatus

import pytest
from playwright.sync_api import expect
from pydantic import BaseModel
from webbpulse.e2e.client import E2EClient

from e2e.console.accessibility import audit, describe
from e2e.console.archived_flags_page import ArchivedFlagsPage
from e2e.console.conftest import ConsoleProject
from e2e.console.flag_list_page import FlagListPage
from e2e.console.sign_in_page import SignInPage

pytestmark = pytest.mark.e2e_writes


class _Flag(BaseModel):
    """The part of a flag the journey reads back."""

    archived: bool


def _create_flag(api: E2EClient, project: ConsoleProject, flag_key: str, flag_name: str) -> None:
    """Create a boolean flag through the API.

    Args:
        api: The signed-in API client.
        project: The journey's project.
        flag_key: The flag's key.
        flag_name: The flag's display name.
    """
    path = f"/v1/orgs/{project.org_id}/projects/{project.project_key}/flags"
    body = {
        "key": flag_key,
        "name": flag_name,
        "kind": "boolean",
        "variations": [{"value": True, "name": "On"}, {"value": False, "name": "Off"}],
        "defaults": {"on_variation": 0, "off_variation": 1},
    }
    response = api.request("POST", path, json=body)
    if response.status_code != HTTPStatus.CREATED:
        pytest.fail(f"POST {path} answered {response.status_code}")


def _is_archived(api: E2EClient, project: ConsoleProject, flag_key: str) -> bool:
    """Read through the API whether a flag is archived.

    Args:
        api: The signed-in API client.
        project: The journey's project.
        flag_key: The flag's key.

    Returns:
        Whether it is archived.
    """
    path = f"/v1/orgs/{project.org_id}/projects/{project.project_key}/flags/{flag_key}"
    response = api.request("GET", path)
    if response.status_code != HTTPStatus.OK:
        pytest.fail(f"GET {path} answered {response.status_code}")
    return _Flag.model_validate_json(response.text).archived


def test_an_archived_flag_is_restored_to_the_flag_list(
    sign_in_page: SignInPage, console_project: ConsoleProject, console_api: E2EClient
) -> None:
    """A flag archived in the console is listed as archived, and restoring it puts it back in the flag list.

    Args:
        sign_in_page: The sign-in page of a fresh signed-out page.
        console_project: The project to work in.
        console_api: The signed-in API client.
    """
    page = sign_in_page.page
    flag_key = f"restore-{secrets.token_hex(4)}"
    flag_name = f"Restore {flag_key}"
    _create_flag(console_api, console_project, flag_key, flag_name)

    sign_in_page.open()
    sign_in_page.sign_in()

    flags = FlagListPage(page, console_project.org_id, console_project.project_key).open()
    flags.open_flag(flag_name, flag_key).archive()
    flags.wait_until_ready()
    expect(flags.flag_link(flag_name)).to_have_count(0)
    if not _is_archived(console_api, console_project, flag_key):
        pytest.fail(f"The console archived {flag_key}, but the API reads it as not archived.")

    archived = ArchivedFlagsPage(page, console_project.org_id, console_project.project_key).open()
    expect(archived.restore_button(flag_name)).to_be_enabled()
    violations = audit(page, "archived_flags")
    archived.restore(flag_name)
    violations += audit(page, "archived_flags_after_restore")
    if _is_archived(console_api, console_project, flag_key):
        pytest.fail(f"The console restored {flag_key}, but the API still reads it as archived.")

    flags.open()
    expect(flags.flag_link(flag_name)).to_be_visible()

    if violations:
        pytest.fail(describe(violations))
