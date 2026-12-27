"""The console's targeting journey on staging: serve one context key a variation of its own.

The run's user signs in through the real console form, opens a boolean flag's targeting page in
the throwaway project's environment, turns the flag on and targets one context key to the
variation nobody else gets. Evaluating the flag through the API then proves the targeted key is
served that variation and another key is not. axe audits the page before and after the edit.

The journey writes, so production's read-only run skips it.
"""

import secrets
from http import HTTPStatus

import pytest
from pydantic import BaseModel
from webbpulse.e2e.client import E2EClient

from e2e.console.accessibility import audit, describe
from e2e.console.conftest import ConsoleProject
from e2e.console.flag_targeting_page import FlagTargetingPage
from e2e.console.sign_in_page import SignInPage
from e2e.isolation_cases import flag_body

pytestmark = pytest.mark.e2e_writes


class _Evaluation(BaseModel):
    """The part of an evaluation the journey reads."""

    value: bool | None
    reason: str


def _create_flag(api: E2EClient, project: ConsoleProject, flag_key: str) -> None:
    """Create a boolean flag through the API.

    Args:
        api: The signed-in API client.
        project: The journey's project.
        flag_key: The flag's key.
    """
    path = f"/v1/orgs/{project.org_id}/projects/{project.project_key}/flags"
    response = api.request("POST", path, json=flag_body(flag_key, f"Targeting {flag_key}"))
    if response.status_code != HTTPStatus.CREATED:
        pytest.fail(f"POST {path} answered {response.status_code}")


def _evaluate(api: E2EClient, project: ConsoleProject, flag_key: str, targeting_key: str) -> _Evaluation:
    """Evaluate a flag for one context key in the project's environment.

    Args:
        api: The signed-in API client.
        project: The journey's project.
        flag_key: The flag's key.
        targeting_key: The context key.

    Returns:
        The evaluation.
    """
    path = f"/v1/orgs/{project.org_id}/projects/{project.project_key}/environments/{project.environment_key}/evaluate"
    response = api.request("POST", path, json={"flag_key": flag_key, "context": {"targetingKey": targeting_key}})
    if response.status_code != HTTPStatus.OK:
        pytest.fail(f"POST {path} answered {response.status_code}")
    return _Evaluation.model_validate_json(response.text)


def test_a_context_key_targeted_in_the_console_is_served_its_variation(
    sign_in_page: SignInPage, console_project: ConsoleProject, console_api: E2EClient
) -> None:
    """Evaluation serves the targeted key the chosen variation and everyone else the fallthrough.

    Args:
        sign_in_page: The sign-in page of a fresh signed-out page.
        console_project: The project to work in.
        console_api: The signed-in API client.
    """
    page = sign_in_page.page
    flag_key = f"targeting-{secrets.token_hex(4)}"
    targeted, other = f"targeted-{secrets.token_hex(4)}", f"other-{secrets.token_hex(4)}"
    _create_flag(console_api, console_project, flag_key)

    sign_in_page.open()
    sign_in_page.sign_in()
    targeting = FlagTargetingPage(
        page,
        console_project.org_id,
        console_project.project_key,
        flag_key,
        console_project.environment_key,
        console_project.environment_name,
    ).open()
    violations = list(audit(page, "flag_targeting"))
    targeting.turn_on()
    targeting.add_target(targeted, "off (false)")
    violations.extend(audit(page, "flag_targeting_with_target"))
    targeting.save(production=console_project.production)

    served = _evaluate(console_api, console_project, flag_key, targeted)
    if served.value is not False or served.reason != "TARGETING_MATCH":
        pytest.fail(f"The targeted key was served {served.value} for {served.reason}, not its variation.")
    fallthrough = _evaluate(console_api, console_project, flag_key, other)
    if fallthrough.value is not True:
        pytest.fail(f"An untargeted key was served {fallthrough.value} for {fallthrough.reason}.")

    if violations:
        pytest.fail(describe(violations))
