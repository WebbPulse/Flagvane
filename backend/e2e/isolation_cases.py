"""The org-scoped routes the staging isolation run aims one org's principal at, and how to seed them.

`run_isolation` sends each case from every tenant at every other tenant's resources, so this
table is the whole staging surface the deployed stack has to refuse. The unit suite walks the
application's own route table in process; `tests/test_isolation_cases.py` holds this table to
that route table, so a new org-scoped route cannot ship without a staging case or a stated
exclusion.
"""

import json
import re
import secrets
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from http import HTTPStatus
from typing import Final, Literal

from webbpulse.e2e.isolation import IsolationCase, JsonValue, ProbeResponse, Requester, SeededResource, Tenant
from webbpulse.tenancy.core import Org

ORG_PATH: Final = "/v1/orgs/{org_id}"
"""The tenant path every case lives under; `org_id` is the kit's default tenant parameter."""

PROJECT: Final = f"{ORG_PATH}/projects/{{project_key}}"
ENVIRONMENT: Final = f"{PROJECT}/environments/{{environment_key}}"
FLAG: Final = f"{PROJECT}/flags/{{flag_key}}"
SDK_KEYS: Final = f"{ENVIRONMENT}/sdk-keys"
BILLING: Final = f"{ORG_PATH}/billing"
MEMBERS: Final = f"{ORG_PATH}/members"
INVITES: Final = f"{ORG_PATH}/invites"
INVITE: Final = f"{INVITES}/{{invite_id}}"

EXCLUDED_ROUTES: Final[Mapping[tuple[str, str], str]] = {}
"""Org-scoped routes the staging run leaves to the unit walk, each with the reason."""

OK: Final = frozenset({HTTPStatus.OK.value})

type BodyBuilder = Callable[[SeededResource], JsonValue]
type Method = Literal["GET", "POST", "PUT", "PATCH", "DELETE"]


_SLUG_UNSAFE: Final = re.compile(r"[^a-z0-9]+")


def org_slug(run_id: str, label: str) -> str:
    """A slug unique to this run and tenant, within the 3 to 40 lowercase characters a slug allows.

    Args:
        run_id: The run's id.
        label: Which of the run's tenants the org is for.

    Returns:
        The slug.
    """
    cleaned = _SLUG_UNSAFE.sub("-", f"{run_id}-{label}".lower()).strip("-")
    return f"e2e-{cleaned[-26:].strip('-')}-{secrets.token_hex(3)}"


class SeedingError(RuntimeError):
    """A request that builds an org's resources did not create what it was asked to."""


@dataclass(frozen=True)
class SeededOrg:
    """The resources the seeding requests created in one org.

    Attributes:
        params: The path parameters naming them: project, environment and flag keys, the SDK key id,
            the pending invite's id, and the owner's user id.
        markers: Text that belongs to the org's resources and must never reach another org.
        project_name: The project's display name.
        flag_name: The flag's display name.
    """

    params: Mapping[str, str]
    markers: tuple[str, ...]
    project_name: str
    flag_name: str


def _created(response: ProbeResponse, what: str) -> ProbeResponse:
    """Raise unless a seeding request answered 201.

    Args:
        response: The response.
        what: The resource the request was creating, for the message.

    Returns:
        The response, for reading what was created.

    Raises:
        SeedingError: When the status is not 201.
    """
    if response.status_code != HTTPStatus.CREATED:
        msg = f"Creating the {what} answered {response.status_code}: {response.text[:300]}"
        raise SeedingError(msg)
    return response


def create_org(client: Requester, slug: str) -> Org:
    """Create an org as the signed-in user and read it back as the kit's org type.

    Args:
        client: The owner's client.
        slug: The new org's slug.

    Returns:
        The org.

    Raises:
        SeedingError: When the create is refused.
    """
    response = client.request("POST", "/v1/orgs", json={"name": f"Isolation {slug}", "slug": slug})
    if response.status_code != HTTPStatus.CREATED:
        msg = f"POST /v1/orgs answered {response.status_code}: {response.text[:300]}"
        raise SeedingError(msg)
    body = json.loads(response.text)
    return Org.model_validate(
        {
            "org_id": body["org_id"],
            "slug": body["slug"],
            "name": body["name"],
            "status": body["status"],
            "created_at": datetime.now(UTC),
        }
    )


def flag_body(key: str, name: str) -> dict[str, JsonValue]:
    """A boolean flag's create body.

    Args:
        key: The flag's key.
        name: The flag's name.

    Returns:
        The body.
    """
    return {
        "key": key,
        "name": name,
        "kind": "boolean",
        "variations": [{"value": True, "name": "on"}, {"value": False, "name": "off"}],
        "defaults": {"on_variation": 0, "off_variation": 1},
    }


def invite_body(tag: str) -> dict[str, JsonValue]:
    """An invite's create body, addressed to the SES mailbox simulator so a staging run mails nobody.

    Args:
        tag: Makes the address unique.

    Returns:
        The body.
    """
    return {"email": f"success+{tag}@simulator.amazonses.com", "role": "viewer"}


def owner_user_id(requester: Requester, org_id: str) -> str:
    """Read the user id of the org's sole member, its owner, from the members list.

    Args:
        requester: The org owner's client.
        org_id: The org.

    Returns:
        The owner's user id.

    Raises:
        SeedingError: When the list is refused or does not hold exactly one owner.
    """
    response = requester.request("GET", f"/v1/orgs/{org_id}/members")
    if response.status_code != HTTPStatus.OK:
        msg = f"Listing the members answered {response.status_code}: {response.text[:300]}"
        raise SeedingError(msg)
    owners = [str(member["user_id"]) for member in json.loads(response.text) if member["role"] == "owner"]
    if len(owners) != 1:
        msg = f"Expected one owner in a fresh org, found {len(owners)}."
        raise SeedingError(msg)
    return owners[0]


def seed_org(requester: Requester, org_id: str, suffix: str | None = None) -> SeededOrg:
    """Create a project, an environment, a flag, an SDK key and an invite in one org, and read its owner's id.

    Args:
        requester: The org owner's client.
        org_id: The org.
        suffix: Makes every key unique to this org; random when omitted.

    Returns:
        The created resources' path parameters and the markers only this org may see.

    Raises:
        SeedingError: When any create request is refused.
    """
    tag = suffix or secrets.token_hex(4)
    project_key, environment_key, flag_key = f"web-{tag}", f"prod-{tag}", f"checkout-{tag}"
    projects = f"/v1/orgs/{org_id}/projects"
    _created(requester.request("POST", projects, json={"key": project_key, "name": f"Web {tag}"}), "project")
    project = f"{projects}/{project_key}"
    environment: dict[str, JsonValue] = {"key": environment_key, "name": f"Prod {tag}"}
    _created(requester.request("POST", f"{project}/environments", json=environment), "environment")
    _created(requester.request("POST", f"{project}/flags", json=flag_body(flag_key, f"Checkout {tag}")), "flag")
    keys = f"{project}/environments/{environment_key}/sdk-keys"
    minted = _created(requester.request("POST", keys, json={"kind": "server", "name": f"Backend {tag}"}), "SDK key")
    key_id = str(json.loads(minted.text)["id"])
    invited = _created(requester.request("POST", f"/v1/orgs/{org_id}/invites", json=invite_body(tag)), "invite")
    params = {
        "project_key": project_key,
        "environment_key": environment_key,
        "flag_key": flag_key,
        "key_id": key_id,
        "invite_id": str(json.loads(invited.text)["invite_id"]),
        "user_id": owner_user_id(requester, org_id),
    }
    return SeededOrg(
        params=params,
        markers=(f"Web {tag}", f"Prod {tag}", f"Checkout {tag}", f"Backend {tag}", f"success+{tag}@"),
        project_name=f"Web {tag}",
        flag_name=f"Checkout {tag}",
    )


def _versioned(_: SeededResource) -> JsonValue:
    """The body of an archive or restore: the version it replaces."""
    return {"version": 1}


def _renamed(_: SeededResource) -> JsonValue:
    """The body of a project, environment or flag update."""
    return {"version": 1, "name": "Intruder"}


def _new_resource(_: SeededResource) -> JsonValue:
    """The body of a project or environment create, with a key no org holds."""
    return {"key": f"intruder-{secrets.token_hex(4)}", "name": "Intruder"}


def _new_flag(_: SeededResource) -> JsonValue:
    """The body of a flag create, with a key no org holds."""
    return flag_body(f"intruder-{secrets.token_hex(4)}", "Intruder")


def _configuration(_: SeededResource) -> JsonValue:
    """The body of a flag's per-environment configuration replace."""
    return {"version": 0, "on": False, "targeting": {"fallthrough": {"variation": 0}}}


def _sdk_key(_: SeededResource) -> JsonValue:
    """The body of an SDK key mint."""
    return {"kind": "server", "name": "Intruder"}


def _evaluation(resource: SeededResource) -> JsonValue:
    """The body of an in-environment evaluation of the owner's flag."""
    return {"flag_key": resource.path_params.get("flag_key", ""), "context": {"targetingKey": "u-1"}}


def _role_change(_: SeededResource) -> JsonValue:
    """The body of a member role change, demoting the owner org's owner."""
    return {"role": "member"}


def _invite(_: SeededResource) -> JsonValue:
    """The body of an invite to an address no org has invited."""
    return invite_body(f"intruder-{secrets.token_hex(4)}")


def _checkout(_: SeededResource) -> JsonValue:
    """The body of a checkout session request."""
    return {"lookup_key": "flagvane-team"}


@dataclass(frozen=True)
class CaseShape:
    """One probed route.

    Attributes:
        method: The HTTP method.
        path: The templated path, as the router declares it.
        body: Builds the request body from the owner's seeded resource; `None` sends none.
        owner_statuses: What the owner must get repeating the request after the intruder, or
            `None` for a write, which the owner repeating would change.
    """

    method: Method
    path: str
    body: BodyBuilder | None = None
    owner_statuses: frozenset[int] | None = None


CASE_SHAPES: Final[tuple[CaseShape, ...]] = (
    CaseShape("GET", f"{ORG_PATH}/projects", owner_statuses=OK),
    CaseShape("POST", f"{ORG_PATH}/projects", _new_resource),
    CaseShape("GET", PROJECT, owner_statuses=OK),
    CaseShape("PATCH", PROJECT, _renamed),
    CaseShape("POST", f"{PROJECT}/archive", _versioned),
    CaseShape("POST", f"{PROJECT}/restore", _versioned),
    CaseShape("GET", f"{PROJECT}/environments", owner_statuses=OK),
    CaseShape("POST", f"{PROJECT}/environments", _new_resource),
    CaseShape("GET", ENVIRONMENT, owner_statuses=OK),
    CaseShape("PATCH", ENVIRONMENT, _renamed),
    CaseShape("POST", f"{ENVIRONMENT}/archive", _versioned),
    CaseShape("POST", f"{ENVIRONMENT}/restore", _versioned),
    CaseShape("POST", f"{ENVIRONMENT}/evaluate", _evaluation),
    CaseShape("GET", f"{PROJECT}/flags", owner_statuses=OK),
    CaseShape("POST", f"{PROJECT}/flags", _new_flag),
    CaseShape("GET", FLAG, owner_statuses=OK),
    CaseShape("PATCH", FLAG, _renamed),
    CaseShape("POST", f"{FLAG}/archive", _versioned),
    CaseShape("POST", f"{FLAG}/restore", _versioned),
    CaseShape("GET", f"{FLAG}/environments/{{environment_key}}", owner_statuses=OK),
    CaseShape("PUT", f"{FLAG}/environments/{{environment_key}}", _configuration),
    CaseShape("GET", SDK_KEYS, owner_statuses=OK),
    CaseShape("POST", SDK_KEYS, _sdk_key),
    CaseShape("POST", f"{SDK_KEYS}/{{key_id}}/revoke"),
    CaseShape("GET", BILLING, owner_statuses=OK),
    CaseShape("POST", f"{BILLING}/checkout-session", _checkout),
    CaseShape("POST", f"{BILLING}/portal-session"),
    CaseShape("GET", MEMBERS, owner_statuses=OK),
    CaseShape("PATCH", f"{MEMBERS}/{{user_id}}", _role_change),
    CaseShape("DELETE", f"{MEMBERS}/{{user_id}}"),
    CaseShape("DELETE", f"{ORG_PATH}/membership"),
    CaseShape("GET", INVITES, owner_statuses=OK),
    CaseShape("POST", INVITES, _invite),
    CaseShape("POST", f"{INVITE}/resend"),
    CaseShape("POST", f"{INVITE}/revoke"),
    CaseShape("DELETE", ORG_PATH),
)
"""Every probed route, the org delete last so no later case targets a deleted org.

A read also proves its path real: the owner sends it after the intruder and must get 200.
"""


def build_cases(seeded: Callable[[Tenant], SeededOrg]) -> tuple[IsolationCase, ...]:
    """Build the isolation cases, each seeding from the owner org's resources.

    Args:
        seeded: The resources already created in a tenant's org, looked up rather than created
            per case so every case in a run targets the same resources.

    Returns:
        One case per route in `CASE_SHAPES`, in its order.
    """

    def seed(tenant: Tenant) -> SeededResource:
        """The owner org's resources as the case's path parameters and markers.

        Args:
            tenant: The owning tenant.

        Returns:
            The seeded resource.
        """
        org = seeded(tenant)
        return SeededResource(path_params=org.params, markers=org.markers)

    return tuple(
        IsolationCase(
            method=shape.method, path=shape.path, seed=seed, body=shape.body, owner_statuses=shape.owner_statuses
        )
        for shape in CASE_SHAPES
    )
