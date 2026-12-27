"""Cross-tenant isolation: every route, called as one org on another org's resources, is refused and leaks nothing.

The shared kit in `webbpulse.e2e.isolation` walks every route the application registers, so a
route added later is covered with no change here. The only Flagvane code is the seeding hook,
which builds a project, an environment, a flag and an SDK key in an org through the API. The SDK
routes take no path parameter, since the key alone chooses the tenant, so a second test aims one
org's SDK key at another org's flags.
"""

import json
import secrets
from collections.abc import Callable
from http import HTTPStatus

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from webbpulse.e2e.isolation import (
    IsolationOrg,
    IsolationReport,
    IsolationSeed,
    IsolationSeeding,
    JsonValue,
    ProbeResponse,
    Requester,
    Tenant,
    assert_isolated,
    run_isolation,
)
from webbpulse.tenancy.core import OrgDirectory

from e2e.isolation_cases import SeededOrg, build_cases, invite_body, owner_user_id, seed_org
from tests.conftest import Tenancy

pytest_plugins = ["webbpulse.e2e.isolation"]


@pytest.fixture
def isolation_app(application: FastAPI) -> FastAPI:
    """The application under test.

    Args:
        application: The application over the test tables.

    Returns:
        The application.
    """
    return application


@pytest.fixture
def isolation_directory(tenancy: Tenancy) -> OrgDirectory:
    """The org directory the kit provisions its orgs in.

    Args:
        tenancy: The test tables and stores.

    Returns:
        The directory.
    """
    return tenancy.directory


@pytest.fixture
def isolation_requester(client_for: Callable[[str], TestClient]) -> Callable[[IsolationOrg], Requester]:
    """Build a client acting as an org's owner.

    Args:
        client_for: Builds a client authenticated as one user.

    Returns:
        A function from an isolation org to its owner's client.
    """

    def build(org: IsolationOrg) -> Requester:
        """Build the owner's client.

        Args:
            org: The org.

        Returns:
            The client.
        """
        return client_for(org.owner_user_id)

    return build


def _created(response: ProbeResponse) -> ProbeResponse:
    """Fail unless a seeding request created its resource.

    Args:
        response: The response.

    Returns:
        The response, for reading what was created.
    """
    assert response.status_code == HTTPStatus.CREATED, response.text
    return response


def _seed(tenant: Tenant) -> IsolationSeeding:
    """Create a project, environment, flag, SDK key and invite in an org through its owner's client.

    Args:
        tenant: The org and its owner's client.

    Returns:
        The path parameters naming the resources and the owner, the SDK key's secret, and bodies for the
        writes whose models validate across fields.
    """
    owner = tenant.requester
    suffix = secrets.token_hex(4)
    project_key, environment_key, flag_key = f"web-{suffix}", f"prod-{suffix}", f"checkout-{suffix}"
    base = f"/v1/orgs/{tenant.org.org_id}/projects"
    _created(owner.request("POST", base, json={"key": project_key, "name": f"Web {suffix}"}))
    project = f"{base}/{project_key}"
    _created(owner.request("POST", f"{project}/environments", json={"key": environment_key, "name": "Prod"}))
    flag: dict[str, JsonValue] = {
        "key": flag_key,
        "name": f"Checkout {suffix}",
        "kind": "boolean",
        "variations": [{"value": True, "name": "on"}, {"value": False, "name": "off"}],
        "defaults": {"on_variation": 0, "off_variation": 1},
    }
    _created(owner.request("POST", f"{project}/flags", json=flag))
    keys = f"{project}/environments/{environment_key}/sdk-keys"
    minted = json.loads(_created(owner.request("POST", keys, json={"kind": "server", "name": "Backend"})).text)
    invites = f"/v1/orgs/{tenant.org.org_id}/invites"
    invited = json.loads(_created(owner.request("POST", invites, json=invite_body(suffix))).text)
    params = {
        "project_key": project_key,
        "environment_key": environment_key,
        "flag_key": flag_key,
        "key_id": minted["id"],
        "sdk_key_secret": minted["secret"],
        "invite_id": invited["invite_id"],
        "user_id": owner_user_id(owner, tenant.org.org_id),
    }
    flags = "/v1/orgs/{org_id}/projects/{project_key}/flags"
    configuration: JsonValue = {"version": 0, "on": False, "targeting": {"fallthrough": {"variation": 0}}}
    bodies: dict[tuple[str, str], JsonValue] = {
        ("POST", flags): {**flag, "key": f"intruder-{suffix}"},
        ("PUT", f"{flags}/{{flag_key}}/environments/{{environment_key}}"): configuration,
        ("PATCH", "/v1/orgs/{org_id}/members/{user_id}"): {"role": "member"},
        ("POST", "/v1/orgs/{org_id}/invites"): invite_body(f"intruder-{suffix}"),
    }
    return IsolationSeeding(params=params, bodies=bodies)


@pytest.fixture
def isolation_seed() -> IsolationSeed:
    """Seed a project, environment, flag and SDK key in an org, each with a key unique to it.

    Returns:
        The seeding hook.
    """
    return _seed


def test_no_route_reaches_another_orgs_resources(isolation_report: IsolationReport) -> None:
    """Every route, as every org on every other org's resources, answers 403 or 404 and leaks nothing.

    Args:
        isolation_report: The kit's findings over the whole application.
    """
    assert_isolated(isolation_report)


def test_an_sdk_key_reaches_only_its_own_orgs_flags(
    isolation_tenants: tuple[Tenant, ...], application: FastAPI
) -> None:
    """An SDK key's config and evaluation answer from its own environment and never name another org's.

    The SDK routes take no path parameter, so the route walk cannot aim them at another org;
    the key alone chooses the tenant, and this probes that choice directly.

    Args:
        isolation_tenants: Two provisioned orgs with their owners' clients.
        application: The application under test.
    """
    owner, intruder = (_seed(tenant).params for tenant in isolation_tenants[:2])
    foreign = {owner[name] for name in ("project_key", "environment_key", "flag_key", "key_id", "sdk_key_secret")}
    headers = {"Authorization": f"Bearer {intruder['sdk_key_secret']}"}
    with TestClient(application) as sdk:
        config = sdk.get("/v1/config", headers=headers)
        evaluation = sdk.post(
            "/v1/evaluate", headers=headers, json={"flag_key": owner["flag_key"], "context": {"targetingKey": "u-1"}}
        )

    assert config.status_code == HTTPStatus.OK, config.text
    assert intruder["flag_key"] in config.text
    assert not [marker for marker in foreign if marker in config.text]
    assert evaluation.status_code == HTTPStatus.NOT_FOUND, evaluation.text
    assert not [marker for marker in foreign - {owner["flag_key"]} if marker in evaluation.text]


def test_the_staging_table_holds_in_process(isolation_tenants: tuple[Tenant, ...]) -> None:
    """Every staging case, sent by each org at the other's seeded resources, is refused and leaks nothing.

    Args:
        isolation_tenants: Two provisioned orgs with their owners' clients.
    """
    seeded: dict[str, SeededOrg] = {
        tenant.org.org_id: seed_org(tenant.requester, tenant.org.org_id) for tenant in isolation_tenants
    }

    assert_isolated(run_isolation(build_cases(lambda tenant: seeded[tenant.org.org_id]), isolation_tenants))
