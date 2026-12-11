"""The verbs the CLI and the MCP server share, built on the management API.

Each read-modify-write reads the current version itself and retries a lost race a few times,
so a caller never has to carry versions around.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Final

from pydantic import JsonValue

from flagvane_cli.client import Evaluation, Flag, FlagEnvironment, FlagvaneApi, Json
from flagvane_cli.errors import ApiError, FlagvaneError
from flagvane_cli.inputs import ROLLOUT_TOTAL, UNITS_PER_PERCENT, FlagKind

CONFLICT_ATTEMPTS: Final = 3
"""How many times a read-modify-write tries before giving up on a version conflict."""

BOOLEAN_VARIATIONS: Final[list[JsonValue]] = [
    {"value": True, "name": "on"},
    {"value": False, "name": "off"},
]
"""The variations a boolean flag gets when none are given."""


def _retrying_conflicts[T](change: Callable[[], T]) -> T:
    """Run a read-modify-write, starting over when someone else changed the resource first.

    Args:
        change: Reads the current version and writes over it.

    Returns:
        What the change returned.

    Raises:
        ApiError: When the conflict outlasts `CONFLICT_ATTEMPTS`, or for any other refusal.
    """
    for _ in range(CONFLICT_ATTEMPTS - 1):
        try:
            return change()
        except ApiError as exc:
            if exc.error_code != "version_conflict":
                raise
    return change()


def resolve_org(api: FlagvaneApi, org: str | None) -> str:
    """The id of the org named by id or slug, or of the caller's only org.

    Args:
        api: The management API.
        org: An org id or slug, or ``None`` to use the caller's only org.

    Returns:
        The org's id.

    Raises:
        FlagvaneError: When no org matches, or none was named and the caller is in several or none.
    """
    memberships = api.list_orgs()
    if org is not None:
        for membership in memberships:
            if org in {membership.org_id, membership.slug}:
                return membership.org_id
        msg = f"You are not a member of an org with the id or slug {org!r}."
        raise FlagvaneError(msg, "List yours with `flagvane orgs list`.")
    if len(memberships) == 1:
        return memberships[0].org_id
    if not memberships:
        msg = "You are not a member of any Flagvane org."
        raise FlagvaneError(msg, "Create one in the Flagvane console, or ask to be invited to one.")
    slugs = ", ".join(sorted(membership.slug for membership in memberships))
    msg = f"You belong to several orgs: {slugs}."
    raise FlagvaneError(msg, "Name one with --org or FLAGVANE_ORG.")


@dataclass(frozen=True, slots=True)
class NewFlag:
    """What a new flag starts as.

    Attributes:
        key: The flag's key.
        name: Its name.
        kind: The type of value it serves.
        variations: Its variations as ``{"value": ..., "name": ...}`` objects; empty gives a
            boolean flag ``on`` and ``off``.
        on_variation: The variation it serves while on before it is configured.
        off_variation: The variation it serves while off before it is configured.
        description: Its description.
        tags: Its tags.
        client_side: Whether client SDK keys may read it.
    """

    key: str
    name: str
    kind: FlagKind = "boolean"
    variations: tuple[JsonValue, ...] = ()
    on_variation: int = 0
    off_variation: int = 1
    description: str = ""
    tags: tuple[str, ...] = ()
    client_side: bool = False

    def body(self) -> Json:
        """The ``FlagCreate`` body.

        Returns:
            The body.

        Raises:
            FlagvaneError: When a non-boolean flag names no variations.
        """
        variations: list[JsonValue] = list(self.variations)
        if not variations:
            if self.kind != "boolean":
                msg = f"A {self.kind} flag needs its variations."
                raise FlagvaneError(msg, "Pass each value with --variation, such as --variation '\"blue\"'.")
            variations = list(BOOLEAN_VARIATIONS)
        return {
            "key": self.key,
            "name": self.name,
            "description": self.description,
            "kind": self.kind,
            "variations": variations,
            "defaults": {"on_variation": self.on_variation, "off_variation": self.off_variation},
            "client_side": self.client_side,
            "tags": list(self.tags),
        }


@dataclass(frozen=True, slots=True)
class FlagRef:
    """One flag, by org, project and key.

    Attributes:
        org_id: The org's id.
        project: The project's key.
        flag: The flag's key.
    """

    org_id: str
    project: str
    flag: str


def create_flag(api: FlagvaneApi, org_id: str, project: str, flag: NewFlag) -> Flag:
    """Create a flag.

    Args:
        api: The management API.
        org_id: The org's id.
        project: The project's key.
        flag: What the flag starts as.

    Returns:
        The created flag.
    """
    return api.create_flag(org_id, project, flag.body())


def update_flag(api: FlagvaneApi, ref: FlagRef, changes: Json) -> Flag:
    """Change a flag's fields, over whatever version is current.

    Args:
        api: The management API.
        ref: The flag.
        changes: The ``FlagUpdate`` fields to change, without ``version``.

    Returns:
        The updated flag.

    Raises:
        FlagvaneError: When there is nothing to change.
    """
    if not changes:
        msg = "Nothing to change."
        raise FlagvaneError(msg, "Name at least one field to change, such as --name.")

    def change() -> Flag:
        """Read the version and write the changes over it.

        Returns:
            The updated flag.
        """
        current = api.get_flag(ref.org_id, ref.project, ref.flag)
        return api.update_flag(ref.org_id, ref.project, ref.flag, {**changes, "version": current.version})

    return _retrying_conflicts(change)


def archive_flag(api: FlagvaneApi, ref: FlagRef) -> Flag:
    """Archive a flag at whatever version is current.

    Args:
        api: The management API.
        ref: The flag.

    Returns:
        The archived flag.
    """
    return _retrying_conflicts(
        lambda: api.archive_flag(
            ref.org_id, ref.project, ref.flag, api.get_flag(ref.org_id, ref.project, ref.flag).version
        )
    )


def restore_flag(api: FlagvaneApi, ref: FlagRef) -> Flag:
    """Restore an archived flag at whatever version is current.

    Args:
        api: The management API.
        ref: The flag.

    Returns:
        The restored flag.
    """
    return _retrying_conflicts(
        lambda: api.restore_flag(
            ref.org_id, ref.project, ref.flag, api.get_flag(ref.org_id, ref.project, ref.flag).version
        )
    )


def rollout_serve(flag: Flag, percentage: float) -> Json:
    """The ``Serve`` that sends a percentage of contexts the flag's on variation and the rest its off one.

    Args:
        flag: The flag, whose defaults name the on and off variations.
        percentage: The share, 0 to 100, served the on variation.

    Returns:
        A fixed variation at 0 and 100 percent, else a rollout whose weights sum to `ROLLOUT_TOTAL`.
    """
    on_variation = flag.defaults.on_variation
    off_variation = flag.defaults.off_variation
    on_weight = round(percentage * UNITS_PER_PERCENT)
    if on_weight >= ROLLOUT_TOTAL or on_variation == off_variation:
        return {"variation": on_variation}
    if on_weight <= 0:
        return {"variation": off_variation}
    return {
        "rollout": {
            "variations": [
                {"variation": on_variation, "weight": on_weight},
                {"variation": off_variation, "weight": ROLLOUT_TOTAL - on_weight},
            ]
        }
    }


def set_rollout(api: FlagvaneApi, ref: FlagRef, environment: str, percentage: float) -> FlagEnvironment:
    """Serve the flag's on variation to a percentage of contexts in one environment.

    Only the fallthrough changes: individual targets, rules, prerequisites and the on/off
    state stay as they are, so a flag that is off stays off until it is toggled on.

    Args:
        api: The management API.
        ref: The flag.
        environment: The environment's key.
        percentage: The share, 0 to 100, served the on variation.

    Returns:
        The configuration as saved.
    """
    definition = api.get_flag(ref.org_id, ref.project, ref.flag)
    serve = rollout_serve(definition, percentage)

    def change() -> FlagEnvironment:
        """Read the configuration and write the new fallthrough over it.

        Returns:
            The configuration as saved.
        """
        current = api.get_flag_environment(ref.org_id, ref.project, ref.flag, environment)
        targeting: Json = {**current.targeting, "fallthrough": serve}
        return api.put_flag_environment(
            ref.org_id, ref.project, ref.flag, environment, version=current.version, on=current.on, targeting=targeting
        )

    return _retrying_conflicts(change)


def toggle_flag(api: FlagvaneApi, ref: FlagRef, environment: str, *, on: bool) -> FlagEnvironment:
    """Turn a flag on or off in one environment, keeping its targeting.

    Args:
        api: The management API.
        ref: The flag.
        environment: The environment's key.
        on: Whether the flag should be on.

    Returns:
        The configuration as saved.
    """

    def change() -> FlagEnvironment:
        """Read the configuration and write the new state over it.

        Returns:
            The configuration as saved.
        """
        current = api.get_flag_environment(ref.org_id, ref.project, ref.flag, environment)
        return api.put_flag_environment(
            ref.org_id, ref.project, ref.flag, environment, version=current.version, on=on, targeting=current.targeting
        )

    return _retrying_conflicts(change)


def evaluate_flag(api: FlagvaneApi, ref: FlagRef, environment: str, context: Json) -> Evaluation:
    """Evaluate a flag for a context in one environment.

    Args:
        api: The management API.
        ref: The flag.
        environment: The environment's key.
        context: The evaluation context.

    Returns:
        What the flag serves.
    """
    return api.evaluate(ref.org_id, ref.project, environment, ref.flag, context)
