"""The console's SDK key journey on staging: create a server key, evaluate a flag with it, revoke it.

The key is created and revoked in the real console, and the SDK evaluation route is asked with
its secret before and after. axe audits the page against WCAG 2.2 AA, with the key active and
with it revoked.

The secret is held in a `SecretStr`, never compared in an assertion, and the page object leaves
the dialog showing it before anything else runs. A failure while it shows leaves a screenshot
with it painted over.

The journey writes, so production's read-only run skips it.
"""

import secrets
import time
from http import HTTPStatus

import pytest
from pydantic import JsonValue, SecretStr
from webbpulse.e2e.client import E2EClient

from e2e.console.accessibility import audit, describe
from e2e.console.conftest import ConsoleProject
from e2e.console.sdk_keys_page import SdkKeysPage
from e2e.console.sign_in_page import SignInPage
from e2e.tenant_path import EVALUATE_PATH, READ_ATTEMPTS, READ_RETRY_SECONDS

pytestmark = pytest.mark.e2e_writes


def _switch_on(api: E2EClient, project: ConsoleProject) -> None:
    """Switch the project's seeded flag on, serving its first variation, through the API.

    Args:
        api: The signed-in API client.
        project: The journey's project.
    """
    path = (
        f"/v1/orgs/{project.org_id}/projects/{project.project_key}"
        f"/flags/{project.flag_key}/environments/{project.environment_key}"
    )
    body: dict[str, JsonValue] = {"version": 0, "on": True, "targeting": {"fallthrough": {"variation": 0}}}
    response = api.request("PUT", path, json=body)
    if response.status_code != HTTPStatus.OK:
        pytest.fail(f"PUT {path} answered {response.status_code}")


def _wait_for_evaluation(anon: E2EClient, key: SecretStr, flag_key: str, expected: HTTPStatus) -> None:
    """Evaluate a flag with an SDK key until the route answers a status, or fail.

    Args:
        anon: The client carrying no session, so the key is the only credential.
        key: The SDK key's secret.
        flag_key: The flag.
        expected: The status to wait for.
    """
    body: dict[str, JsonValue] = {"flag_key": flag_key, "context": {"targetingKey": f"e2e-{secrets.token_hex(4)}"}}
    statuses: list[int] = []
    for attempt in range(READ_ATTEMPTS):
        if attempt:
            time.sleep(READ_RETRY_SECONDS)
        response = anon.request(
            "POST", EVALUATE_PATH, json=body, headers={"Authorization": f"Bearer {key.get_secret_value()}"}
        )
        if response.status_code == expected:
            return
        statuses.append(response.status_code)
    pytest.fail(f"POST {EVALUATE_PATH} answered {statuses}, never {expected.value}.", pytrace=False)


def test_a_key_created_in_the_console_evaluates_until_it_is_revoked(
    sign_in_page: SignInPage, console_project: ConsoleProject, console_api: E2EClient, anon: E2EClient
) -> None:
    """The SDK route accepts a server key created in the console and refuses it once revoked there.

    Args:
        sign_in_page: The sign-in page of a fresh signed-out page.
        console_project: The project to work in.
        console_api: The signed-in API client.
        anon: The client carrying no session.
    """
    page = sign_in_page.page
    name = f"Journey {secrets.token_hex(4)}"
    _switch_on(console_api, console_project)

    sign_in_page.open()
    sign_in_page.sign_in()

    keys = SdkKeysPage(page, console_project.org_id, console_project.project_key).open()
    key = keys.create_server_key(name)
    violations = audit(page, "sdk_keys")
    _wait_for_evaluation(anon, key, console_project.flag_key, HTTPStatus.OK)

    keys.revoke(name)
    violations += audit(page, "sdk_keys_with_revoked")
    _wait_for_evaluation(anon, key, console_project.flag_key, HTTPStatus.UNAUTHORIZED)

    if violations:
        pytest.fail(describe(violations))
