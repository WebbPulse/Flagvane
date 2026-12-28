"""Tests for the management API routes."""

from collections.abc import Awaitable, Callable, Mapping
from http import HTTPStatus

import pytest
from fastapi.testclient import TestClient
from pydantic import JsonValue
from webbpulse.tenancy.core import OrgContext, OrgId, WriteCondition

from app.models import (
    MAX_CLAUSE_VALUES,
    MAX_PREREQUISITES,
    MAX_RULES,
    MAX_TARGET_VALUES,
    MAX_TARGETING_BYTES,
    MAX_TARGETS,
    EnvironmentUpdate,
    FlagEnvironmentUpdate,
    ProjectUpdate,
    Serve,
    Targeting,
)
from app.store import MAX_ARCHIVED_READS
from tests.conftest import OUTSIDER, OWNER, Tenancy

type Json = dict[str, JsonValue]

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


def test_list_flags_can_list_only_archived_ones(owner: TestClient, seeded: str) -> None:
    """``archived=only`` pages through archived flags, reading past live ones, until none is left."""
    for key in ("a", "b", "c", "d", "e"):
        owner.post(f"{seeded}/flags", json={**BOOLEAN_FLAG, "key": key})
    for key in ("c", "e"):
        owner.post(f"{seeded}/flags/{key}/archive", json={"version": 1})

    first = owner.get(f"{seeded}/flags", params={"archived": "only", "limit": 1}).json()
    second = owner.get(f"{seeded}/flags", params={"archived": "only", "limit": 1, "cursor": first["cursor"]}).json()
    rest = owner.get(f"{seeded}/flags", params={"archived": "only", "limit": 1, "cursor": second["cursor"]}).json()

    assert [flag["key"] for flag in first["items"]] == ["c"]
    assert [flag["key"] for flag in second["items"]] == ["e"]
    assert (rest["items"], rest["cursor"]) == ([], None)


def test_archived_paging_stops_reading_and_answers_a_cursor(owner: TestClient, seeded: str) -> None:
    """A long stretch of live flags answers an empty page whose cursor leads on to the archived flag."""
    for index in range(MAX_ARCHIVED_READS):
        created = owner.post(f"{seeded}/flags", json={**BOOLEAN_FLAG, "key": f"a-{index:02}"})
        assert created.status_code == HTTPStatus.CREATED
    owner.post(f"{seeded}/flags/new-checkout/archive", json={"version": 1})

    first = owner.get(f"{seeded}/flags", params={"archived": "only", "limit": 1}).json()
    second = owner.get(f"{seeded}/flags", params={"archived": "only", "limit": 1, "cursor": first["cursor"]}).json()

    assert first["items"] == []
    assert first["cursor"] is not None
    assert [flag["key"] for flag in second["items"]] == ["new-checkout"]


def test_archived_paging_finds_a_flag_on_the_last_allowed_read(owner: TestClient, seeded: str) -> None:
    """The last read a request may make still counts."""
    for index in range(MAX_ARCHIVED_READS - 1):
        owner.post(f"{seeded}/flags", json={**BOOLEAN_FLAG, "key": f"a-{index:02}"})
    owner.post(f"{seeded}/flags/new-checkout/archive", json={"version": 1})

    page = owner.get(f"{seeded}/flags", params={"archived": "only", "limit": 1}).json()

    assert [flag["key"] for flag in page["items"]] == ["new-checkout"]


def test_archived_only_lists_no_live_flag_whatever_else_is_asked(owner: TestClient, seeded: str) -> None:
    """``archived=only`` wins over ``include_archived``, and a restored flag leaves the list."""
    params = {"archived": "only", "include_archived": True}
    before = owner.get(f"{seeded}/flags", params=params).json()
    owner.post(f"{seeded}/flags/new-checkout/archive", json={"version": 1})
    archived = owner.get(f"{seeded}/flags", params=params).json()
    owner.post(f"{seeded}/flags/new-checkout/restore", json={"version": 2})
    restored = owner.get(f"{seeded}/flags", params=params).json()

    assert before["items"] == []
    assert [flag["key"] for flag in archived["items"]] == ["new-checkout"]
    assert restored["items"] == []


def test_the_archived_filter_is_validated_and_only_on_flags(owner: TestClient, base: str, seeded: str) -> None:
    """An unknown filter value is refused, as is the filter on a list without it."""
    unknown = owner.get(f"{seeded}/flags", params={"archived": "all"})
    projects = owner.get(f"{base}/projects", params={"archived": "only"})
    missing = owner.get(f"{base}/projects/missing/flags", params={"archived": "only"})

    assert unknown.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    assert projects.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    assert missing.status_code == HTTPStatus.NOT_FOUND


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
def test_variations_must_match_the_kind(owner: TestClient, seeded: str, kind: str, values: list[JsonValue]) -> None:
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


@pytest.mark.parametrize("key", ["archived", "new", "Archived", "NEW"])
def test_a_reserved_flag_key_is_refused(owner: TestClient, seeded: str, key: str) -> None:
    """A flag cannot take the key of a console page, in any letter case, and the refusal says why."""
    response = owner.post(f"{seeded}/flags", json={**BOOLEAN_FLAG, "key": key})

    assert response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    assert f"The flag key '{key}' is reserved. Choose another key." in response.text
    assert owner.get(f"{seeded}/flags/{key}").status_code == HTTPStatus.NOT_FOUND


@pytest.mark.parametrize("key", ["new-flag", "archived.2026", "renew"])
def test_a_key_containing_a_reserved_word_is_accepted(owner: TestClient, seeded: str, key: str) -> None:
    """Only the whole key is reserved."""
    assert owner.post(f"{seeded}/flags", json={**BOOLEAN_FLAG, "key": key}).status_code == HTTPStatus.CREATED


@pytest.mark.parametrize("key", ["archived", "new"])
def test_projects_and_environments_may_use_the_reserved_flag_keys(owner: TestClient, base: str, key: str) -> None:
    """The keys are reserved for flags alone."""
    project = owner.post(f"{base}/projects", json={"key": key, "name": key})
    environment = owner.post(f"{base}/projects/{key}/environments", json={"key": key, "name": key})

    assert (project.status_code, environment.status_code) == (HTTPStatus.CREATED, HTTPStatus.CREATED)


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
    """A ``matches`` pattern the SDKs refuse is refused with 422 and a message saying what to write."""
    clause = {"attribute": "email", "op": "matches", "values": ["(?P<x>a)"]}
    targeting = {"fallthrough": {"variation": 0}, "rules": [{"id": "r", "clauses": [clause], "variation": 0}]}

    response = owner.put(
        f"{seeded}/flags/new-checkout/environments/production",
        json={"version": 0, "on": True, "targeting": targeting},
    )

    assert response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    details = response.json()["details"]
    assert any(
        detail["field"] == "targeting.rules.0.clauses.0" and "a+ instead of (a+)+" in detail["message"]
        for detail in details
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


def _null_refused(response_json: JsonValue, field: str) -> bool:
    """Whether a 422 body names a field as refused for being null.

    Args:
        response_json: The response body.
        field: The field's dotted location under the request body.

    Returns:
        True when one of its details names the field and the null.
    """
    if not isinstance(response_json, dict):
        return False
    details = response_json.get("details")
    if not isinstance(details, list):
        return False
    return any(
        isinstance(detail, dict) and detail.get("field") == field and "not null" in str(detail.get("message"))
        for detail in details
    )


@pytest.mark.parametrize("field", ["name", "description"])
def test_a_null_project_field_is_refused(owner: TestClient, base: str, field: str) -> None:
    """A project PATCH setting a field to null is refused with 422 and changes nothing."""
    owner.post(f"{base}/projects", json={"key": "web", "name": "Web", "description": "Site"})

    response = owner.patch(f"{base}/projects/web", json={"version": 1, field: None})

    assert response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    assert _null_refused(response.json(), field)
    stored = owner.get(f"{base}/projects/web").json()
    assert (stored["name"], stored["description"], stored["version"]) == ("Web", "Site", 1)


@pytest.mark.parametrize("field", ["name", "description"])
def test_a_null_environment_field_is_refused(owner: TestClient, seeded: str, field: str) -> None:
    """An environment PATCH setting a field to null is refused with 422 and changes nothing."""
    response = owner.patch(f"{seeded}/environments/production", json={"version": 1, field: None})

    assert response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    assert _null_refused(response.json(), field)
    assert owner.get(f"{seeded}/environments/production").json()["version"] == 1


@pytest.mark.parametrize("field", ["name", "description", "variations", "defaults", "client_side", "tags"])
def test_a_null_flag_field_is_refused(owner: TestClient, seeded: str, field: str) -> None:
    """A flag PATCH setting a field to null is refused with 422 and changes nothing."""
    response = owner.patch(f"{seeded}/flags/new-checkout", json={"version": 1, field: None})

    assert response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    assert _null_refused(response.json(), field)
    assert owner.get(f"{seeded}/flags/new-checkout").json()["version"] == 1


def test_an_omitted_field_keeps_its_value(owner: TestClient, seeded: str) -> None:
    """A flag PATCH carrying only the version changes nothing but the version."""
    before = owner.get(f"{seeded}/flags/new-checkout").json()

    response = owner.patch(f"{seeded}/flags/new-checkout", json={"version": 1})

    assert response.status_code == HTTPStatus.OK
    after = response.json()
    assert after["version"] == before["version"] + 1
    unchanged = ("name", "description", "variations", "defaults", "client_side", "tags")
    assert {field: after[field] for field in unchanged} == {field: before[field] for field in unchanged}


@pytest.mark.parametrize("model", ["ProjectUpdate", "EnvironmentUpdate", "FlagUpdate"])
def test_update_bodies_do_not_advertise_null(owner: TestClient, model: str) -> None:
    """The OpenAPI document offers no null type and no null default on any update field."""
    schema = owner.get("/openapi.json").json()["components"]["schemas"][model]

    for name, field in schema["properties"].items():
        assert "anyOf" not in field, name
        assert field.get("type") != "null", name
        assert "default" not in field, name


def test_update_models_refuse_null_in_python_too() -> None:
    """The update models refuse null wherever they are built, not only behind the router."""
    for body in (ProjectUpdate, EnvironmentUpdate):
        with pytest.raises(ValueError, match="not null"):
            body.model_validate({"version": 1, "name": None})


def _clause_with_values(count: int) -> Json:
    """Targeting with one rule whose clause lists many operands.

    Args:
        count: How many operands.

    Returns:
        The targeting.
    """
    clause: Json = {"attribute": "email", "op": "in", "values": [f"user-{n}" for n in range(count)]}
    return {"fallthrough": {"variation": 0}, "rules": [{"id": "r", "clauses": [clause], "variation": 0}]}


@pytest.mark.parametrize(
    "targeting",
    [
        {"fallthrough": {"variation": 0}, "targets": [{"values": ["k"] * (MAX_TARGET_VALUES + 1), "variation": 0}]},
        _clause_with_values(MAX_CLAUSE_VALUES + 1),
        {"fallthrough": {"variation": 0}, "targets": [{"values": ["k"], "variation": 0}] * (MAX_TARGETS + 1)},
        {
            "fallthrough": {"variation": 0},
            "rules": [{"id": f"r{n}", "clauses": [], "variation": 0} for n in range(MAX_RULES + 1)],
        },
        {"fallthrough": {"variation": 0}, "prerequisites": [{"key": "p", "variation": 0}] * (MAX_PREREQUISITES + 1)},
        {"fallthrough": {"variation": 0}, "targets": [{"values": ["k" * (MAX_TARGETING_BYTES + 1)], "variation": 0}]},
    ],
    ids=["target-values", "clause-values", "targets", "rules", "prerequisites", "total-size"],
)
def test_oversized_targeting_is_refused(owner: TestClient, seeded: str, targeting: Json) -> None:
    """Targeting too large for one stored item is refused with 422, not a storage error."""
    path = f"{seeded}/flags/new-checkout/environments/production"

    response = owner.put(path, json={"version": 0, "on": True, "targeting": targeting})

    assert response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    assert owner.get(path).json()["version"] == 0


def test_targeting_at_the_limits_is_accepted(owner: TestClient, seeded: str) -> None:
    """Targeting at every count limit, and within the size limit, saves."""
    targeting = _clause_with_values(MAX_CLAUSE_VALUES)
    targeting["targets"] = [{"values": [f"k{n}" for n in range(MAX_TARGET_VALUES)], "variation": 0}]

    response = owner.put(
        f"{seeded}/flags/new-checkout/environments/production",
        json={"version": 0, "on": True, "targeting": targeting},
    )

    assert response.status_code == HTTPStatus.OK


type Rival = Callable[[OrgContext], Awaitable[object]]


def _lose_the_race(monkeypatch: pytest.MonkeyPatch, tenancy: Tenancy, rival: Rival) -> None:
    """Make a rival write land after the store's version check but before its conditional write.

    Args:
        monkeypatch: Wraps the table's conditional write.
        tenancy: The test tables and stores, shared with the application.
        rival: The write that lands first, given the request's org context.
    """
    table = tenancy.store.table
    original = table.put
    pending = [rival]

    async def racing(
        ctx: OrgContext,
        entity: str,
        sk: str,
        item: Mapping[str, object],
        *parts: str,
        condition: WriteCondition | str | None = None,
    ) -> None:
        """Run the rival write once, then the write the store asked for.

        Args:
            ctx: The request's org context.
            entity: The entity name.
            sk: The item's sort key.
            item: The item's attributes.
            parts: Parent identifiers in the partition key.
            condition: The write's condition.
        """
        if pending:
            await pending.pop()(ctx)
        await original(ctx, entity, sk, item, *parts, condition=condition)

    monkeypatch.setattr(table, "put", racing)


def test_a_lost_update_race_is_a_conflict(
    monkeypatch: pytest.MonkeyPatch, tenancy: Tenancy, owner: TestClient, base: str
) -> None:
    """A PATCH whose conditional write loses to a rival write is refused with 409, keeping the rival's."""
    owner.post(f"{base}/projects", json={"key": "web", "name": "Web"})

    async def rival(ctx: OrgContext) -> object:
        """Rename the project first.

        Args:
            ctx: The request's org context.

        Returns:
            The renamed project.
        """
        return await tenancy.store.update_project(ctx, "web", ProjectUpdate(version=1, name="Rival"))

    _lose_the_race(monkeypatch, tenancy, rival)

    response = owner.patch(f"{base}/projects/web", json={"version": 1, "name": "Mine"})

    assert response.status_code == HTTPStatus.CONFLICT
    assert response.json()["error_code"] == "version_conflict"
    assert owner.get(f"{base}/projects/web").json()["name"] == "Rival"


def test_a_lost_flag_environment_race_is_a_conflict(
    monkeypatch: pytest.MonkeyPatch, tenancy: Tenancy, owner: TestClient, seeded: str
) -> None:
    """A configuration PUT whose conditional write loses to a rival write is refused with 409."""
    path = f"{seeded}/flags/new-checkout/environments/production"

    async def rival(ctx: OrgContext) -> object:
        """Save the configuration first, off.

        Args:
            ctx: The request's org context.

        Returns:
            The saved configuration.
        """
        body = FlagEnvironmentUpdate(version=0, on=False, targeting=Targeting(fallthrough=Serve(variation=1)))
        return await tenancy.store.put_flag_environment(ctx, "web", "new-checkout", "production", body)

    _lose_the_race(monkeypatch, tenancy, rival)

    response = owner.put(path, json={"version": 0, "on": True, "targeting": TARGETING})

    assert response.status_code == HTTPStatus.CONFLICT
    assert response.json()["error_code"] == "version_conflict"
    stored = owner.get(path).json()
    assert (stored["on"], stored["version"], stored["targeting"]["fallthrough"]["variation"]) == (False, 1, 1)
