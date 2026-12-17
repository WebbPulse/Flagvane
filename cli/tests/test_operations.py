"""Tests for the verbs the CLI and the MCP server share."""

import json

import pytest

from flagvane_cli import operations
from flagvane_cli.client import Flag, Json
from flagvane_cli.errors import ApiError, FlagvaneError
from flagvane_cli.inputs import ROLLOUT_TOTAL
from flagvane_cli.operations import FlagRef, NewFlag
from tests.fakes import ORG_ID, ORG_SLUG, FakeFlagvane, boolean_flag

PRIOR_VERSION = 3

REF = FlagRef(org_id=ORG_ID, project="web", flag="checkout")


def _flag() -> Flag:
    """The default boolean flag as a model.

    Returns:
        The flag.
    """
    return Flag.model_validate(boolean_flag())


@pytest.mark.parametrize(
    ("percentage", "expected"),
    [
        (0, {"variation": 1}),
        (100, {"variation": 0}),
        (
            25,
            {"rollout": {"variations": [{"variation": 0, "weight": 25_000}, {"variation": 1, "weight": 75_000}]}},
        ),
        (
            12.345,
            {"rollout": {"variations": [{"variation": 0, "weight": 12_345}, {"variation": 1, "weight": 87_655}]}},
        ),
    ],
)
def test_rollout_serve_splits_on_and_off_variations(percentage: float, expected: dict[str, object]) -> None:
    """A percentage becomes weights out of the rollout total, or a fixed variation at the ends."""
    serve = operations.rollout_serve(_flag(), percentage)

    assert serve == expected
    rollout = serve.get("rollout")
    if isinstance(rollout, dict):
        variations = rollout["variations"]
        assert isinstance(variations, list)
        assert sum(int(str(item["weight"])) for item in variations if isinstance(item, dict)) == ROLLOUT_TOTAL


def test_set_rollout_changes_only_the_fallthrough() -> None:
    """Targets, rules and the on/off state survive a rollout change."""
    fake = FakeFlagvane()
    targeting: Json = {
        "fallthrough": {"variation": 1},
        "targets": [{"variation": 0, "values": ["user-1"]}],
        "rules": [],
        "prerequisites": [],
    }
    fake.configs["checkout", "production"] = {
        **fake.config("checkout", "production"),
        "on": True,
        "version": PRIOR_VERSION,
        "targeting": targeting,
    }

    saved = operations.set_rollout(fake.api(), REF, "production", 40)

    assert saved.on is True
    assert saved.version == PRIOR_VERSION + 1
    assert saved.targeting["targets"] == targeting["targets"]
    assert saved.targeting["fallthrough"] == {
        "rollout": {"variations": [{"variation": 0, "weight": 40_000}, {"variation": 1, "weight": 60_000}]}
    }


def test_toggle_keeps_targeting_and_sends_the_read_version() -> None:
    """Turning a flag on writes over the version it read, leaving targeting alone."""
    fake = FakeFlagvane()

    saved = operations.toggle_flag(fake.api(), REF, "staging", on=True)

    assert saved.on is True
    assert saved.targeting == fake.config("checkout", "staging")["targeting"]
    (write,) = fake.writes()
    assert json.loads(write.content)["version"] == 0


def test_writes_retry_a_lost_race() -> None:
    """A version conflict is retried from a fresh read."""
    lost_races = 2
    fake = FakeFlagvane(conflicts=lost_races)

    archived = operations.archive_flag(fake.api(), REF)

    assert archived.archived is True
    assert len(fake.writes()) == lost_races + 1


def test_writes_give_up_after_repeated_conflicts() -> None:
    """A conflict that outlasts every attempt reaches the caller with the API's message and a hint."""
    fake = FakeFlagvane(conflicts=operations.CONFLICT_ATTEMPTS)

    with pytest.raises(ApiError) as caught:
        operations.restore_flag(fake.api(), REF)

    assert caught.value.error_code == "version_conflict"
    assert "Run the command again" in caught.value.hint


def test_update_sends_only_the_changes_and_the_current_version() -> None:
    """An update reads the version and sends it with the changed fields."""
    fake = FakeFlagvane()

    updated = operations.update_flag(fake.api(), REF, {"name": "Checkout v2"})

    assert updated.name == "Checkout v2"
    (write,) = fake.writes()
    assert json.loads(write.content) == {"name": "Checkout v2", "version": 1}


def test_update_with_nothing_to_change_is_refused_before_any_request() -> None:
    """An empty update fails locally with a hint."""
    fake = FakeFlagvane()

    with pytest.raises(FlagvaneError, match="Nothing to change"):
        operations.update_flag(fake.api(), REF, {})

    assert fake.requests == []


def test_new_boolean_flag_gets_true_and_false() -> None:
    """A boolean flag with no variations serves true while on and false while off."""
    body = NewFlag(key="beta", name="Beta").body()

    assert body["variations"] == list(operations.BOOLEAN_VARIATIONS)
    assert body["defaults"] == {"on_variation": 0, "off_variation": 1}


def test_new_string_flag_needs_variations() -> None:
    """A non-boolean flag without variations is refused with a hint naming --variation."""
    with pytest.raises(FlagvaneError) as caught:
        NewFlag(key="theme", name="Theme", kind="string").body()

    assert "--variation" in caught.value.hint


def test_resolve_org_by_slug_id_or_only_membership() -> None:
    """An org resolves from its slug or id, or is the caller's only one."""
    api = FakeFlagvane().api()

    assert operations.resolve_org(api, ORG_SLUG) == ORG_ID
    assert operations.resolve_org(api, ORG_ID) == ORG_ID
    assert operations.resolve_org(api, None) == ORG_ID


def test_resolve_org_refuses_unknown_and_ambiguous() -> None:
    """An unknown org, or several with none named, fails with a hint."""
    fake = FakeFlagvane()
    fake.memberships.append({"org_id": "org_2", "slug": "beta", "name": "Beta", "role": "viewer"})
    api = fake.api()

    with pytest.raises(FlagvaneError, match="not a member"):
        operations.resolve_org(api, "nope")
    with pytest.raises(FlagvaneError) as caught:
        operations.resolve_org(api, None)
    assert "--org" in caught.value.hint


def test_resolve_org_with_no_memberships() -> None:
    """A caller in no org is told how to get one."""
    fake = FakeFlagvane(memberships=[])

    with pytest.raises(FlagvaneError, match="not a member of any"):
        operations.resolve_org(fake.api(), None)
