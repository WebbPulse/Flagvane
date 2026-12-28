"""The console's environments journey on staging: create an environment and archive it.

Both steps happen in the real console and are read back through the API. axe audits the page
against WCAG 2.2 AA, with the environment live and with it archived.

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
from e2e.console.conftest import ConsoleProject
from e2e.console.environments_page import EnvironmentsPage
from e2e.console.sign_in_page import SignInPage

pytestmark = pytest.mark.e2e_writes


class _Environment(BaseModel):
    """The part of an environment the journey reads back."""

    key: str
    archived: bool


class _EnvironmentPage(BaseModel):
    """The part of a page of environments the journey reads back."""

    items: list[_Environment]


def _is_archived(api: E2EClient, project: ConsoleProject, environment_key: str) -> bool:
    """Read through the API whether an environment is archived.

    Args:
        api: The signed-in API client.
        project: The journey's project.
        environment_key: The environment's key.

    Returns:
        Whether it is archived.
    """
    path = f"/v1/orgs/{project.org_id}/projects/{project.project_key}/environments"
    response = api.request("GET", path, params={"include_archived": "true"})
    if response.status_code != HTTPStatus.OK:
        pytest.fail(f"GET {path} answered {response.status_code}")
    items = _EnvironmentPage.model_validate_json(response.text).items
    found = [item.archived for item in items if item.key == environment_key]
    if not found:
        pytest.fail(f"The API does not list the environment {environment_key}.")
    return found[0]


def test_an_environment_is_created_and_archived(
    sign_in_page: SignInPage, console_project: ConsoleProject, console_api: E2EClient
) -> None:
    """An environment created in the console exists in the API, and archiving it there archives it.

    Args:
        sign_in_page: The sign-in page of a fresh signed-out page.
        console_project: The project to work in.
        console_api: The signed-in API client.
    """
    page = sign_in_page.page
    key = f"journey-{secrets.token_hex(4)}"
    name = f"Journey {key}"

    sign_in_page.open()
    sign_in_page.sign_in()

    environments = EnvironmentsPage(page, console_project.org_id, console_project.project_key).open()
    environments.create(name, key)
    violations = audit(page, "environments")
    if _is_archived(console_api, console_project, key):
        pytest.fail(f"The console created {key}, but the API reads it as archived.")

    environments.archive(name)
    environments.show_archived()
    expect(environments.restore_button(name)).to_be_visible()
    violations += audit(page, "environments_with_archived")
    if not _is_archived(console_api, console_project, key):
        pytest.fail(f"The console archived {key}, but the API reads it as not archived.")

    if violations:
        pytest.fail(describe(violations))
