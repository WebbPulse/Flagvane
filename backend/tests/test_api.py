"""Tests for the management API routes."""

from collections.abc import Callable
from http import HTTPStatus
from typing import Any

import pytest
from fastapi.testclient import TestClient
from webbpulse.tenancy.core import OrgId

from tests.conftest import OUTSIDER, OWNER, Tenancy

type Json = dict[str, Any]

SALT_HEX_LENGTH = 32
STAGING_VERSION_AFTER_FOUR_CHANGES = 4

BOOLEAN_FLAG: Json = {
    "key": "new-checkout",
    "name": "New checkout",
    "kind": "boolean",
    "variations": [{"value": True, "name": "on"}, {"value": False, "name": "off"}],
    "defaults": {"on_variation": 0, "off_variation": 1},
}


@pytest.fixture
def org(tenancy: Tenancy) -> OrgId:
    """An org owned by `OWNER`.

    Args:
        tenancy: The test tables and stores.

    Returns:
        The org's id.
    """
    return tenancy.create_org("acme")


@pytest.fixture
def owner(client_for: Callable[[str], TestClient]) -> TestClient:
    """A client authenticated as `OWNER`.

    Args:
        client_for: Builds authenticated clients.

    Returns:
        The client.
    """
    return client_for(OWNER)


@pytest.fixture
def base(org: OrgId) -> str:
    """The path prefix of the org's routes.

    Args:
        org: The org.

    Returns:
        The prefix.
    """
    return f"/v1/orgs/{org}"


@pytest.fixture
def seeded(owner: TestClient, base: str) -> str:
    """Create project ``web``, environment ``production`` and flag ``new-checkout``.

    Args:
        owner: A client authenticated as the org owner.
        base: The org's path prefix.

    Returns:
        The project's path.
    """
    project = f"{base}/projects/web"
    assert owner.post(f"{base}/projects", json={"key": "web", "name": "Web"}).status_code == HTTPStatus.CREATED
    created = owner.post(f"{project}/environments", json={"key": "production", "name": "Production"})
    assert created.status_code == HTTPStatus.CREATED
    assert owner.post(f"{project}/flags", json=BOOLEAN_FLAG).status_code == HTTPStatus.CREATED
    return project


def test_create_and_read_a_project(owner: TestClient, base: str) -> None:
    """A created project reads back at version 1, live."""
    created = owner.post(f"{base}/projects", json={"key": "web", "name": "Web", "description": "Site"})

    assert created.status_code == HTTPStatus.CREATED
    body = created.json()
    assert (body["key"], body["name"], body["description"], body["version"], body["archived"]) == (
        "web",
        "Web",
        "Site",
        1,
        False,
    )
    assert owner.get(f"{base}/projects/web").json() == body


def test_creating_a_duplicate_key_is_a_conflict(owner: TestClient, base: str) -> None:
    """A second project with the same key is refused with 409."""
    owner.post(f"{base}/projects", json={"key": "web", "name": "Web"})

    response = owner.post(f"{base}/projects", json={"key": "web", "name": "Again"})

    assert response.status_code == HTTPStatus.CONFLICT
    assert response.json()["error_code"] == "already_exists"


def test_list_projects_pages_and_hides_archived(owner: TestClient, base: str) -> None:
    """Listing pages through projects and leaves archived ones out unless asked."""
    for key in ("a", "b", "c"):
        owner.post(f"{base}/projects", json={"key": key, "name": key})
    owner.post(f"{base}/projects/b/archive", json={"version": 1})

    first = owner.get(f"{base}/projects", params={"limit": 2}).json()
    second = owner.get(f"{base}/projects", params={"limit": 2, "cursor": first["cursor"]}).json()
    everything = owner.get(f"{base}/projects", params={"include_archived": True}).json()

    assert [p["key"] for p in first["items"] + second["items"]] == ["a", "c"]
    assert second["cursor"] is None
    assert [p["key"] for p in everything["items"]] == ["a", "b", "c"]


def test_a_malformed_cursor_is_a_bad_request(owner: TestClient, base: str) -> None:
    """A cursor the service did not issue is refused with 400."""
    response = owner.get(f"{base}/projects", params={"cursor": "not-a-cursor"})

    assert response.status_code == HTTPStatus.BAD_REQUEST


def test_update_a_project_bumps_its_version(owner: TestClient, base: str) -> None:
    """A PATCH at the current version changes only the given fields and bumps the version."""
    owner.post(f"{base}/projects", json={"key": "web", "name": "Web", "description": "Site"})

    response = owner.patch(f"{base}/projects/web", json={"version": 1, "name": "Website"})

    assert response.status_code == HTTPStatus.OK
    assert (response.json()["name"], response.json()["description"], response.json()["version"]) == (
        "Website",
        "Site",
        2,
    )


def test_a_stale_write_is_a_conflict(owner: TestClient, base: str) -> None:
    """A PATCH at a version that is no longer current is refused with 409 and changes nothing."""
    owner.post(f"{base}/projects", json={"key": "web", "name": "Web"})
    owner.patch(f"{base}/projects/web", json={"version": 1, "name": "First"})

    response = owner.patch(f"{base}/projects/web", json={"version": 1, "name": "Second"})

    assert response.status_code == HTTPStatus.CONFLICT
    assert response.json()["error_code"] == "version_conflict"
    assert owner.get(f"{base}/projects/web").json()["name"] == "First"


def test_archive_and_restore_a_project(owner: TestClient, base: str) -> None:
    """Archiving keeps the project readable, refuses changes, and restoring lifts that."""
    owner.post(f"{base}/projects", json={"key": "web", "name": "Web"})

    archived = owner.post(f"{base}/projects/web/archive", json={"version": 1})
    read_back = owner.get(f"{base}/projects/web").json()
    refused = owner.patch(f"{base}/projects/web", json={"version": 2, "name": "No"})
    restored = owner.post(f"{base}/projects/web/restore", json={"version": 2})

    assert (archived.status_code, archived.json()["archived"]) == (HTTPStatus.OK, True)
    assert read_back["archived"] is True
    assert refused.status_code == HTTPStatus.CONFLICT
    assert refused.json()["error_code"] == "archived"
    assert (restored.json()["archived"], restored.json()["version"]) == (False, 3)


def test_nothing_can_be_created_under_an_archived_project(owner: TestClient, base: str) -> None:
    """An archived project refuses new environments and flags."""
    owner.post(f"{base}/projects", json={"key": "web", "name": "Web"})
    owner.post(f"{base}/projects/web/archive", json={"version": 1})

    environment = owner.post(f"{base}/projects/web/environments", json={"key": "dev", "name": "Dev"})
    flag = owner.post(f"{base}/projects/web/flags", json=BOOLEAN_FLAG)

    assert (environment.status_code, flag.status_code) == (HTTPStatus.CONFLICT, HTTPStatus.CONFLICT)


def test_there_is_no_delete(seeded: str, owner: TestClient) -> None:
    """Resources are archived, never deleted."""
    assert owner.delete(seeded).status_code == HTTPStatus.METHOD_NOT_ALLOWED
    assert owner.delete(f"{seeded}/flags/new-checkout").status_code == HTTPStatus.METHOD_NOT_ALLOWED


def test_environment_crud(owner: TestClient, seeded: str) -> None:
    """Environments are created, read, listed, updated, archived and restored."""
    created = owner.post(f"{seeded}/environments", json={"key": "staging", "name": "Staging"})
    updated = owner.patch(f"{seeded}/environments/staging", json={"version": 1, "description": "Pre-prod"})
    archived = owner.post(f"{seeded}/environments/staging/archive", json={"version": 2})
    listed = owner.get(f"{seeded}/environments").json()
    restored = owner.post(f"{seeded}/environments/staging/restore", json={"version": 3})

    assert created.status_code == HTTPStatus.CREATED
    assert created.json()["project_key"] == "web"
    assert updated.json()["description"] == "Pre-prod"
    assert archived.json()["archived"] is True
    assert [e["key"] for e in listed["items"]] == ["production"]
    assert restored.json()["archived"] is False
    assert owner.get(f"{seeded}/environments/staging").json()["version"] == STAGING_VERSION_AFTER_FOUR_CHANGES


def test_unknown_resources_are_not_found(owner: TestClient, base: str, seeded: str) -> None:
    """Reads of absent resources, or under an absent parent, answer 404."""
    assert owner.get(f"{base}/projects/missing").status_code == HTTPStatus.NOT_FOUND
    assert owner.get(f"{base}/projects/missing/flags").status_code == HTTPStatus.NOT_FOUND
    assert owner.get(f"{seeded}/environments/missing").status_code == HTTPStatus.NOT_FOUND
    assert owner.get(f"{seeded}/flags/missing").status_code == HTTPStatus.NOT_FOUND
    assert owner.get(f"{seeded}/flags/new-checkout/environments/missing").status_code == HTTPStatus.NOT_FOUND


def test_create_a_flag(owner: TestClient, seeded: str) -> None:
    """A created flag carries its kind, variations, defaults and a generated salt."""
    flag = owner.get(f"{seeded}/flags/new-checkout").json()

    assert flag["kind"] == "boolean"
    assert [v["value"] for v in flag["variations"]] == [True, False]
    assert flag["defaults"] == {"on_variation": 0, "off_variation": 1}
    assert flag["client_side"] is False
    assert len(flag["salt"]) == SALT_HEX_LENGTH


@pytest.mark.parametrize(
    ("kind", "values"),
    [
        ("boolean", [True, "yes"]),
        ("string", ["a", 1]),
        ("number", [1, True]),
    ],
)
def test_variations_must_match_the_kind(owner: TestClient, seeded: str, kind: str, values: list[Any]) -> None:
    """A variation of the wrong kind is refused with 422."""
    body = {**BOOLEAN_FLAG, "key": "typed", "kind": kind, "variations": [{"value": v} for v in values]}

    response = owner.post(f"{seeded}/flags", json=body)

    assert response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY


def test_json_flags_take_any_value(owner: TestClient, seeded: str) -> None:
    """A JSON flag serves objects, arrays and scalars alike."""
    variations = [{"value": {"theme": "dark"}}, {"value": [1, 2]}, {"value": None}]
    body = {**BOOLEAN_FLAG, "key": "config", "kind": "json", "variations": variations}

    assert owner.post(f"{seeded}/flags", json=body).status_code == HTTPStatus.CREATED


def test_defaults_must_name_a_variation(owner: TestClient, seeded: str) -> None:
    """A default variation index past the last variation is refused with 422."""
    body = {**BOOLEAN_FLAG, "key": "broken", "defaults": {"on_variation": 0, "off_variation": 2}}

    assert owner.post(f"{seeded}/flags", json=body).status_code == HTTPStatus.UNPROCESSABLE_ENTITY


def test_unknown_fields_are_refused(owner: TestClient, seeded: str) -> None:
    """A body with a field the API does not define is refused with 422."""
    body = {**BOOLEAN_FLAG, "key": "extra", "salt": "chosen"}

    assert owner.post(f"{seeded}/flags", json=body).status_code == HTTPStatus.UNPROCESSABLE_ENTITY


def test_update_a_flag(owner: TestClient, seeded: str) -> None:
    """A flag's variations can change value and grow, and its other fields can change."""
    variations = [{"value": True, "name": "enabled"}, {"value": False}, {"value": False, "name": "spare"}]

    response = owner.patch(
        f"{seeded}/flags/new-checkout",
        json={"version": 1, "variations": variations, "client_side": True, "tags": ["checkout"]},
    )

    assert response.status_code == HTTPStatus.OK
    body = response.json()
    assert (len(body["variations"]), body["client_side"], body["tags"], body["version"]) == (3, True, ["checkout"], 2)


def test_a_flag_update_cannot_remove_variations(owner: TestClient, seeded: str) -> None:
    """Removing a variation is refused with 422, since targeting refers to them by index."""
    response = owner.patch(f"{seeded}/flags/new-checkout", json={"version": 1, "variations": [{"value": True}]})

    assert response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    assert owner.get(f"{seeded}/flags/new-checkout").json()["version"] == 1


def test_a_flag_update_keeps_the_kind(owner: TestClient, seeded: str) -> None:
    """A changed variation must still be of the flag's kind."""
    response = owner.patch(
        f"{seeded}/flags/new-checkout", json={"version": 1, "variations": [{"value": True}, {"value": "no"}]}
    )

    assert response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY


def test_flag_list_archive_and_restore(owner: TestClient, seeded: str) -> None:
    """Flags list, archive out of the default listing, and restore."""
    archived = owner.post(f"{seeded}/flags/new-checkout/archive", json={"version": 1})
    listed = owner.get(f"{seeded}/flags").json()
    restored = owner.post(f"{seeded}/flags/new-checkout/restore", json={"version": 2})

    assert archived.json()["archived"] is True
    assert listed["items"] == []
    assert restored.json()["archived"] is False
    assert [f["key"] for f in owner.get(f"{seeded}/flags").json()["items"]] == ["new-checkout"]


def test_archiving_twice_changes_nothing(owner: TestClient, seeded: str) -> None:
    """Archiving an archived flag answers it unchanged."""
    owner.post(f"{seeded}/flags/new-checkout/archive", json={"version": 1})

    again = owner.post(f"{seeded}/flags/new-checkout/archive", json={"version": 2})

    assert (again.status_code, again.json()["version"]) == (HTTPStatus.OK, 2)


def test_an_unsaved_flag_environment_serves_the_defaults(owner: TestClient, seeded: str) -> None:
    """Before it is first saved, a flag is off in an environment and serves its defaults."""
    config = owner.get(f"{seeded}/flags/new-checkout/environments/production").json()

    assert config["on"] is False
    assert config["version"] == 0
    assert config["updated_at"] is None
    assert config["targeting"]["off_variation"] == 1
    assert config["targeting"]["fallthrough"] == {"variation": 0, "rollout": None}


TARGETING: Json = {
    "off_variation": 1,
    "fallthrough": {"rollout": {"variations": [{"variation": 0, "weight": 25000}, {"variation": 1, "weight": 75000}]}},
    "targets": [{"values": ["vip"], "variation": 0}],
    "rules": [
        {
            "id": "staff",
            "clauses": [{"attribute": "email", "op": "ends_with", "values": ["@example.com"]}],
            "variation": 0,
        }
    ],
}


def test_save_a_flag_environment(owner: TestClient, seeded: str) -> None:
    """Saving the configuration turns the flag on with its rules, and it reads back."""
    path = f"{seeded}/flags/new-checkout/environments/production"

    saved = owner.put(path, json={"version": 0, "on": True, "targeting": TARGETING})

    assert saved.status_code == HTTPStatus.OK
    assert (saved.json()["on"], saved.json()["version"]) == (True, 1)
    read = owner.get(path).json()
    assert read == saved.json()
    assert read["targeting"]["rules"][0]["clauses"][0]["values"] == ["@example.com"]


def test_a_stale_flag_environment_write_is_a_conflict(owner: TestClient, seeded: str) -> None:
    """Saving over a version other than the stored one is refused with 409."""
    path = f"{seeded}/flags/new-checkout/environments/production"
    owner.put(path, json={"version": 0, "on": True, "targeting": TARGETING})

    response = owner.put(path, json={"version": 0, "on": False, "targeting": TARGETING})

    assert response.status_code == HTTPStatus.CONFLICT
    assert owner.get(path).json()["on"] is True


def test_flag_environments_are_independent(owner: TestClient, seeded: str) -> None:
    """Saving a flag in one environment leaves it at its defaults in another."""
    owner.post(f"{seeded}/environments", json={"key": "staging", "name": "Staging"})
    owner.put(
        f"{seeded}/flags/new-checkout/environments/production",
        json={"version": 0, "on": True, "targeting": TARGETING},
    )

    staging = owner.get(f"{seeded}/flags/new-checkout/environments/staging").json()

    assert (staging["on"], staging["version"]) == (False, 0)


@pytest.mark.parametrize(
    "targeting",
    [
        {"fallthrough": {"variation": 2}},
        {"fallthrough": {"variation": 0}, "off_variation": 5},
        {"fallthrough": {"variation": 0}, "targets": [{"values": ["a"], "variation": 9}]},
        {"fallthrough": {"rollout": {"variations": [{"variation": 3, "weight": 100000}]}}},
        {"fallthrough": {"variation": 0}, "rules": [{"id": "r", "clauses": [], "variation": 4}]},
    ],
)
def test_targeting_must_name_real_variations(owner: TestClient, seeded: str, targeting: Json) -> None:
    """A variation index the flag does not have is refused with 422."""
    response = owner.put(
        f"{seeded}/flags/new-checkout/environments/production",
        json={"version": 0, "on": True, "targeting": targeting},
    )

    assert response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY


@pytest.mark.parametrize(
    "targeting",
    [
        {"fallthrough": {}},
        {"fallthrough": {"variation": 0, "rollout": {"variations": [{"variation": 0, "weight": 100000}]}}},
        {"fallthrough": {"rollout": {"variations": [{"variation": 0, "weight": 99999}]}}},
        {"fallthrough": {"variation": 0}, "rules": [{"id": "r", "clauses": [], "variation": 0}] * 2},
        {"fallthrough": {"variation": 0}, "rules": [{"id": "r", "clauses": [{"op": "nope", "values": []}]}]},
    ],
)
def test_malformed_targeting_is_refused(owner: TestClient, seeded: str, targeting: Json) -> None:
    """Targeting outside the snapshot schema is refused with 422."""
    response = owner.put(
        f"{seeded}/flags/new-checkout/environments/production",
        json={"version": 0, "on": True, "targeting": targeting},
    )

    assert response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY


def test_a_non_portable_pattern_is_refused_naming_the_clause(owner: TestClient, seeded: str) -> None:
    """A ``matches`` pattern outside the portable dialect, such as a named group, is refused with 422."""
    clause = {"attribute": "email", "op": "matches", "values": ["(?P<x>a)"]}
    targeting = {"fallthrough": {"variation": 0}, "rules": [{"id": "r", "clauses": [clause], "variation": 0}]}

    response = owner.put(
        f"{seeded}/flags/new-checkout/environments/production",
        json={"version": 0, "on": True, "targeting": targeting},
    )

    assert response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    details = response.json()["details"]
    assert any(
        detail["field"] == "targeting.rules.0.clauses.0" and "portable" in detail["message"] for detail in details
    )


def test_a_portable_pattern_is_accepted(owner: TestClient, seeded: str) -> None:
    """A ``matches`` pattern in the portable dialect saves."""
    clause = {"attribute": "email", "op": "matches", "values": ["^[a-z]+@example\\.com$"]}
    targeting = {"fallthrough": {"variation": 0}, "rules": [{"id": "r", "clauses": [clause], "variation": 0}]}

    response = owner.put(
        f"{seeded}/flags/new-checkout/environments/production",
        json={"version": 0, "on": True, "targeting": targeting},
    )

    assert response.status_code == HTTPStatus.OK


def test_an_archived_flag_refuses_configuration(owner: TestClient, seeded: str) -> None:
    """An archived flag's configuration cannot change."""
    owner.post(f"{seeded}/flags/new-checkout/archive", json={"version": 1})

    response = owner.put(
        f"{seeded}/flags/new-checkout/environments/production",
        json={"version": 0, "on": True, "targeting": TARGETING},
    )

    assert response.status_code == HTTPStatus.CONFLICT


def test_another_orgs_resources_are_not_found(
    tenancy: Tenancy, client_for: Callable[[str], TestClient], owner: TestClient, seeded: str
) -> None:
    """A member of another org gets 404 on every route of this org, reads and writes alike."""
    del owner
    tenancy.create_org("rival", owner=OUTSIDER)
    outsider = client_for(OUTSIDER)

    assert outsider.get(seeded).status_code == HTTPStatus.NOT_FOUND
    assert outsider.get(f"{seeded}/flags/new-checkout").status_code == HTTPStatus.NOT_FOUND
    assert outsider.patch(seeded, json={"version": 1, "name": "Mine"}).status_code == HTTPStatus.NOT_FOUND
    assert outsider.post(f"{seeded}/flags", json=BOOLEAN_FLAG).status_code == HTTPStatus.NOT_FOUND


def test_an_org_sees_only_its_own_resources(
    tenancy: Tenancy, client_for: Callable[[str], TestClient], owner: TestClient, seeded: str
) -> None:
    """Two orgs may use the same keys without seeing each other's resources."""
    del owner, seeded
    rival = tenancy.create_org("rival", owner=OUTSIDER)
    outsider = client_for(OUTSIDER)
    rival_base = f"/v1/orgs/{rival}"

    assert outsider.get(f"{rival_base}/projects").json()["items"] == []
    assert outsider.get(f"{rival_base}/projects/web").status_code == HTTPStatus.NOT_FOUND
    created = outsider.post(f"{rival_base}/projects", json={"key": "web", "name": "Rival web"})
    assert created.status_code == HTTPStatus.CREATED


def test_unknown_or_malformed_orgs_are_not_found(owner: TestClient) -> None:
    """An org id that does not exist, or is not an org id, answers 404."""
    assert owner.get("/v1/orgs/01J00000000000000000000000/projects").status_code == HTTPStatus.NOT_FOUND
    assert owner.get("/v1/orgs/not-an-org/projects").status_code == HTTPStatus.NOT_FOUND


def test_a_viewer_reads_but_cannot_write(
    tenancy: Tenancy, client_for: Callable[[str], TestClient], org: OrgId, seeded: str
) -> None:
    """A viewer may read flags but every write is refused with 403."""
    tenancy.add_member(org, "user-viewer", "viewer")
    viewer = client_for("user-viewer")

    assert viewer.get(f"{seeded}/flags/new-checkout").status_code == HTTPStatus.OK
    assert viewer.post(f"{seeded}/flags", json=BOOLEAN_FLAG).status_code == HTTPStatus.FORBIDDEN
    assert viewer.patch(seeded, json={"version": 1, "name": "No"}).status_code == HTTPStatus.FORBIDDEN


@pytest.mark.parametrize("key", ["has space", "-leading", "a#b", "x" * 129])
def test_malformed_path_keys_are_refused(owner: TestClient, base: str, key: str) -> None:
    """A path key outside the key pattern never reaches storage."""
    response = owner.get(f"{base}/projects/{key}")

    assert response.status_code in {HTTPStatus.NOT_FOUND, HTTPStatus.UNPROCESSABLE_ENTITY}


def test_the_openapi_document_is_published(owner: TestClient) -> None:
    """The OpenAPI document lists every management route."""
    paths = owner.get("/openapi.json").json()["paths"]

    assert set(paths) >= {
        "/v1/orgs/{org_id}/projects",
        "/v1/orgs/{org_id}/projects/{project_key}",
        "/v1/orgs/{org_id}/projects/{project_key}/archive",
        "/v1/orgs/{org_id}/projects/{project_key}/restore",
        "/v1/orgs/{org_id}/projects/{project_key}/environments",
        "/v1/orgs/{org_id}/projects/{project_key}/environments/{environment_key}",
        "/v1/orgs/{org_id}/projects/{project_key}/flags",
        "/v1/orgs/{org_id}/projects/{project_key}/flags/{flag_key}",
        "/v1/orgs/{org_id}/projects/{project_key}/flags/{flag_key}/environments/{environment_key}",
    }
