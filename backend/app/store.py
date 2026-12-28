"""The flag store: projects, environments, flags and per-environment flag configuration.

Everything lives in the org-scoped flags table through `webbpulse.tenancy`, so every key
leads with the caller's ``org_id`` and a read can never return another org's item:

- ``<org_id>#PROJECT`` / ``<project_key>``: a project.
- ``<org_id>#ENVIRONMENT#<project_key>`` / ``<environment_key>``: an environment.
- ``<org_id>#FLAG#<project_key>`` / ``<flag_key>``: a flag definition.
- ``<org_id>#FLAG_CONFIG#<project_key>#<environment_key>`` / ``<flag_key>``: a flag's
  configuration in one environment, so one query reads an environment's whole config.
- ``<org_id>#SNAPSHOT_TOKENS#<project_key>`` / ``<environment_key>``: the environment's
  snapshot tokens, the unguessable path segments that authorize CDN reads, as the attributes
  ``server`` and ``client``. Unlike resources, it is replaced in place when a token rotates.

Each item stores its resource as the JSON attribute ``doc`` and its version as ``version``,
which every replacing write conditions on. A flag configuration keeps its targeting, the rule
operands and targeting keys, apart in the single attribute ``targeting``, the one payload that
is sealed under the org's key. Nothing is ever deleted; resources are archived instead.

Every change that alters what an environment's SDKs see republishes that environment's config
snapshots through the store's `SnapshotPublisher`: a flag change republishes every live
environment of its project, a configuration change or an environment restore just that one.
Revoking an SDK key rotates its variant's snapshot token, and archiving an environment or a
project rotates both, so a key that can no longer read the API cannot keep reading the CDN.
"""

import asyncio
import secrets
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final

from boto3.dynamodb.conditions import Attr, ConditionBase
from pydantic import BaseModel
from webbpulse.dynamodb import ConditionFailed
from webbpulse.pagination import PageResult, aiter_all
from webbpulse.tenancy.core import OrgContext, OrgPage
from webbpulse.tenancy.store import MAX_QUERY_LIMIT, OrgScopedRepository

from app.models import (
    Environment,
    EnvironmentCreate,
    EnvironmentUpdate,
    Flag,
    FlagCreate,
    FlagEnvironment,
    FlagEnvironmentUpdate,
    FlagUpdate,
    Project,
    ProjectCreate,
    ProjectUpdate,
    Resource,
    ResourceUpdate,
    Serve,
    Targeting,
    variation_problems,
)
from app.publisher import SnapshotPublisher, SnapshotTokens
from app.snapshot import SNAPSHOT_VARIANTS, ConfigSnapshot, SnapshotVariant, client_hash_salt, environment_snapshot

PROJECT: Final = "PROJECT"
ENVIRONMENT: Final = "ENVIRONMENT"
FLAG: Final = "FLAG"
FLAG_CONFIG: Final = "FLAG_CONFIG"
SNAPSHOT_TOKENS: Final = "SNAPSHOT_TOKENS"

DOC: Final = "doc"
"""The attribute holding a resource's JSON."""

TARGETING: Final = "targeting"
"""The attribute holding a flag configuration's targeting JSON, the payload that is sealed."""

VERSION: Final = "version"
"""The attribute every replacing write conditions on."""

MAX_ARCHIVED_READS: Final = 10
"""The most pages of flags one request reads while looking for archived ones."""

_SALT_BYTES: Final = 16

type Problems = list[tuple[tuple[str | int, ...], str]]


class StoreError(Exception):
    """A request the store refuses."""


class NotFoundError(StoreError):
    """The resource, or a parent it needs, does not exist in the caller's org."""


class AlreadyExistsError(StoreError):
    """A resource with that key already exists."""


class VersionConflictError(StoreError):
    """The resource changed since the caller read it."""


class ArchivedError(StoreError):
    """The resource, or a parent it needs, is archived and refuses changes."""


class InvalidChangeError(StoreError):
    """A change that is well formed alone but inconsistent with what is stored.

    Attributes:
        problems: Each problem's location under the request body and its message.
    """

    def __init__(self, problems: Problems) -> None:
        """Remember the problems.

        Args:
            problems: Each problem's location under the request body and its message.
        """
        super().__init__("; ".join(message for _, message in problems))
        self.problems = problems


def _now() -> datetime:
    """The current UTC time.

    Returns:
        An aware datetime.
    """
    return datetime.now(UTC)


@dataclass(frozen=True, slots=True)
class _Kind[R: Resource]:
    """How one resource kind is stored.

    Attributes:
        entity: The partition entity name.
        model: The resource model.
    """

    entity: str
    model: type[R]


_PROJECTS: Final = _Kind(PROJECT, Project)
_ENVIRONMENTS: Final = _Kind(ENVIRONMENT, Environment)
_FLAGS: Final = _Kind(FLAG, Flag)


class FlagStore:
    """Tenant-scoped reads and writes of projects, environments, flags and flag configuration."""

    def __init__(
        self,
        table: OrgScopedRepository,
        *,
        clock: Callable[[], datetime] = _now,
        publisher: SnapshotPublisher | None = None,
    ) -> None:
        """Wrap the flags table.

        Args:
            table: The org-scoped flags table.
            clock: Returns the current time, for timestamps.
            publisher: Publishes an environment's config snapshots after every flag change,
                defaulting to the one the settings describe.
        """
        self.table = table
        self.clock = clock
        self.publisher = publisher if publisher is not None else SnapshotPublisher.from_settings()

    def _expecting(self, version: int) -> ConditionBase:
        """The condition that a write replaces the stored item at one version.

        Args:
            version: The stored version the write replaces; 0 requires that no item exists.

        Returns:
            A condition on the item at the write's key.
        """
        if version == 0:
            return Attr(self.table.partition_attribute).not_exists()
        return Attr(VERSION).eq(version)

    @staticmethod
    def _item(resource: Resource) -> dict[str, object]:
        """The stored attributes of a resource.

        Args:
            resource: The resource.

        Returns:
            Its JSON and its version.
        """
        return {DOC: resource.model_dump_json(), VERSION: resource.version}

    async def _find[R: Resource](self, ctx: OrgContext, kind: _Kind[R], key: str, *parts: str) -> R | None:
        """Read one resource, or ``None`` when absent.

        Args:
            ctx: The request's org context.
            kind: The resource kind.
            key: The resource key.
            parts: Parent keys in the partition key.

        Returns:
            The resource, or ``None``.
        """
        item = await self.table.get(ctx, kind.entity, key, *parts)
        if item is None:
            return None
        return kind.model.model_validate_json(str(item[DOC]))

    async def _get[R: Resource](self, ctx: OrgContext, kind: _Kind[R], key: str, *parts: str) -> R:
        """Read one resource.

        Args:
            ctx: The request's org context.
            kind: The resource kind.
            key: The resource key.
            parts: Parent keys in the partition key.

        Returns:
            The resource.

        Raises:
            NotFoundError: When it does not exist in the caller's org.
        """
        resource = await self._find(ctx, kind, key, *parts)
        if resource is None:
            msg = f"No {kind.entity.lower()} {key!r}."
            raise NotFoundError(msg)
        return resource

    async def _live[R: Resource](self, ctx: OrgContext, kind: _Kind[R], key: str, *parts: str) -> R:
        """Read one resource that may be written under.

        Args:
            ctx: The request's org context.
            kind: The resource kind.
            key: The resource key.
            parts: Parent keys in the partition key.

        Returns:
            The resource.

        Raises:
            NotFoundError: When it does not exist in the caller's org.
            ArchivedError: When it is archived.
        """
        resource = await self._get(ctx, kind, key, *parts)
        if resource.archived:
            msg = f"The {kind.entity.lower()} {key!r} is archived."
            raise ArchivedError(msg)
        return resource

    async def _create[R: Resource](self, ctx: OrgContext, kind: _Kind[R], resource: R, *parts: str) -> R:
        """Write a new resource.

        Args:
            ctx: The request's org context.
            kind: The resource kind.
            resource: The resource, at version 1.
            parts: Parent keys in the partition key.

        Returns:
            The resource as written.

        Raises:
            AlreadyExistsError: When a resource with its key already exists, archived or not.
        """
        try:
            await self.table.put(
                ctx, kind.entity, resource.key, self._item(resource), *parts, condition=self._expecting(0)
            )
        except ConditionFailed as exc:
            msg = f"A {kind.entity.lower()} with key {resource.key!r} already exists."
            raise AlreadyExistsError(msg) from exc
        return resource

    async def _replace[R: Resource](
        self,
        ctx: OrgContext,
        kind: _Kind[R],
        current: R,
        changes: Mapping[str, object],
        *parts: str,
    ) -> R:
        """Write a changed resource over the version it was read at.

        Args:
            ctx: The request's org context.
            kind: The resource kind.
            current: The resource as read.
            changes: The fields to change, as JSON-compatible values.
            parts: Parent keys in the partition key.

        Returns:
            The resource as written, one version on.

        Raises:
            VersionConflictError: When another write landed since it was read.
        """
        updated = kind.model.model_validate(
            {
                **current.model_dump(mode="json"),
                **changes,
                VERSION: current.version + 1,
                "updated_at": self.clock().isoformat(),
            }
        )
        try:
            await self.table.put(
                ctx, kind.entity, current.key, self._item(updated), *parts, condition=self._expecting(current.version)
            )
        except ConditionFailed as exc:
            msg = f"The {kind.entity.lower()} {current.key!r} changed; re-read it and retry."
            raise VersionConflictError(msg) from exc
        return updated

    @staticmethod
    def _check_version(current: Resource, version: int) -> None:
        """Refuse a change based on a version other than the stored one.

        Args:
            current: The resource as stored.
            version: The version the caller read.

        Raises:
            VersionConflictError: When they differ.
        """
        if current.version != version:
            msg = f"Version {version} is stale; the current version is {current.version}. Re-read it and retry."

            raise VersionConflictError(msg)

    async def _update[R: Resource](
        self,
        ctx: OrgContext,
        kind: _Kind[R],
        key: str,
        body: ResourceUpdate,
        *parts: str,
    ) -> R:
        """Apply an update body to a live resource.

        Args:
            ctx: The request's org context.
            kind: The resource kind.
            key: The resource key.
            body: The update; only the fields it sets change.
            parts: Parent keys in the partition key.

        Returns:
            The updated resource.
        """
        current = await self._live(ctx, kind, key, *parts)
        self._check_version(current, body.version)
        changes = body.model_dump(mode="json", exclude_unset=True, exclude={VERSION})
        return await self._replace(ctx, kind, current, changes, *parts)

    async def _set_archived[R: Resource](
        self,
        ctx: OrgContext,
        kind: _Kind[R],
        key: str,
        version: int,
        *parts: str,
        archived: bool,
    ) -> R:
        """Archive or restore a resource. Repeating the current state changes nothing.

        Args:
            ctx: The request's org context.
            kind: The resource kind.
            key: The resource key.
            version: The version the caller read.
            parts: Parent keys in the partition key.
            archived: Whether to archive it or restore it.

        Returns:
            The resource as it now stands.
        """
        current = await self._get(ctx, kind, key, *parts)
        self._check_version(current, version)
        if current.archived == archived:
            return current
        return await self._replace(ctx, kind, current, {"archived": archived}, *parts)

    async def _page[R: Resource](
        self,
        ctx: OrgContext,
        kind: _Kind[R],
        *parts: str,
        cursor: str | None,
        limit: int,
        include_archived: bool,
    ) -> OrgPage[R]:
        """Read one page of a kind's resources under one parent.

        Archived resources are left out of a page unless asked for, so a page may hold fewer
        than ``limit`` items while a cursor still follows.

        Args:
            ctx: The request's org context.
            kind: The resource kind.
            parts: Parent keys in the partition key.
            cursor: The cursor a previous page returned.
            limit: The most items to read.
            include_archived: Whether to include archived resources.

        Returns:
            The page and the cursor for the next one.
        """
        page = await self.table.query(ctx, kind.entity, parts=parts, cursor=cursor, limit=limit)
        resources = (kind.model.model_validate_json(str(item[DOC])) for item in page.items)
        return OrgPage(
            items=tuple(resource for resource in resources if include_archived or not resource.archived),
            cursor=page.cursor,
        )

    def _new[R: Resource](self, kind: _Kind[R], fields: Mapping[str, object]) -> R:
        """Build a new resource at version 1.

        Args:
            kind: The resource kind.
            fields: The resource's own fields, as JSON-compatible values.

        Returns:
            The resource.
        """
        moment = self.clock().isoformat()
        return kind.model.model_validate(
            {**fields, VERSION: 1, "archived": False, "created_at": moment, "updated_at": moment}
        )

    async def create_project(self, ctx: OrgContext, body: ProjectCreate) -> Project:
        """Create a project.

        Args:
            ctx: The request's org context.
            body: The project to create.

        Returns:
            The created project.
        """
        return await self._create(ctx, _PROJECTS, self._new(_PROJECTS, body.model_dump(mode="json")))

    async def get_project(self, ctx: OrgContext, project_key: str) -> Project:
        """Read a project.

        Args:
            ctx: The request's org context.
            project_key: The project.

        Returns:
            The project.
        """
        return await self._get(ctx, _PROJECTS, project_key)

    async def list_projects(
        self, ctx: OrgContext, *, cursor: str | None, limit: int, include_archived: bool
    ) -> OrgPage[Project]:
        """Read one page of the org's projects.

        Args:
            ctx: The request's org context.
            cursor: The cursor a previous page returned.
            limit: The most projects to read.
            include_archived: Whether to include archived projects.

        Returns:
            The page.
        """
        return await self._page(ctx, _PROJECTS, cursor=cursor, limit=limit, include_archived=include_archived)

    async def update_project(self, ctx: OrgContext, project_key: str, body: ProjectUpdate) -> Project:
        """Update a project.

        Args:
            ctx: The request's org context.
            project_key: The project.
            body: The update.

        Returns:
            The updated project.
        """
        return await self._update(ctx, _PROJECTS, project_key, body)

    async def set_project_archived(self, ctx: OrgContext, project_key: str, version: int, *, archived: bool) -> Project:
        """Archive or restore a project.

        Args:
            ctx: The request's org context.
            project_key: The project.
            version: The version the caller read.
            archived: Whether to archive or restore it.

        Returns:
            The project.
        """
        project = await self._set_archived(ctx, _PROJECTS, project_key, version, archived=archived)
        if archived:
            environments = await self._all(ctx, _ENVIRONMENTS, project_key)
            await asyncio.gather(*(self._retire_environment(ctx, project_key, env.key) for env in environments))
        else:
            await self._publish_project(ctx, project_key)
        return project

    async def create_environment(self, ctx: OrgContext, project_key: str, body: EnvironmentCreate) -> Environment:
        """Create an environment in a live project.

        Args:
            ctx: The request's org context.
            project_key: The project.
            body: The environment to create.

        Returns:
            The created environment.
        """
        await self._live(ctx, _PROJECTS, project_key)
        environment = self._new(_ENVIRONMENTS, {**body.model_dump(mode="json"), "project_key": project_key})
        return await self._create(ctx, _ENVIRONMENTS, environment, project_key)

    async def get_environment(self, ctx: OrgContext, project_key: str, environment_key: str) -> Environment:
        """Read an environment.

        Args:
            ctx: The request's org context.
            project_key: The project.
            environment_key: The environment.

        Returns:
            The environment.
        """
        return await self._get(ctx, _ENVIRONMENTS, environment_key, project_key)

    async def require_live_environment(self, ctx: OrgContext, project_key: str, environment_key: str) -> Environment:
        """Read an environment that may be written under: it and its project are live.

        Args:
            ctx: The request's org context.
            project_key: The project.
            environment_key: The environment.

        Returns:
            The environment.
        """
        await self._live(ctx, _PROJECTS, project_key)
        return await self._live(ctx, _ENVIRONMENTS, environment_key, project_key)

    async def list_environments(
        self, ctx: OrgContext, project_key: str, *, cursor: str | None, limit: int, include_archived: bool
    ) -> OrgPage[Environment]:
        """Read one page of a project's environments.

        Args:
            ctx: The request's org context.
            project_key: The project.
            cursor: The cursor a previous page returned.
            limit: The most environments to read.
            include_archived: Whether to include archived environments.

        Returns:
            The page.
        """
        await self._get(ctx, _PROJECTS, project_key)
        return await self._page(
            ctx, _ENVIRONMENTS, project_key, cursor=cursor, limit=limit, include_archived=include_archived
        )

    async def update_environment(
        self, ctx: OrgContext, project_key: str, environment_key: str, body: EnvironmentUpdate
    ) -> Environment:
        """Update an environment in a live project.

        Args:
            ctx: The request's org context.
            project_key: The project.
            environment_key: The environment.
            body: The update.

        Returns:
            The updated environment.
        """
        await self._live(ctx, _PROJECTS, project_key)
        return await self._update(ctx, _ENVIRONMENTS, environment_key, body, project_key)

    async def set_environment_archived(
        self, ctx: OrgContext, project_key: str, environment_key: str, version: int, *, archived: bool
    ) -> Environment:
        """Archive or restore an environment in a live project.

        Args:
            ctx: The request's org context.
            project_key: The project.
            environment_key: The environment.
            version: The version the caller read.
            archived: Whether to archive or restore it.

        Returns:
            The environment.
        """
        await self._live(ctx, _PROJECTS, project_key)
        environment = await self._set_archived(
            ctx, _ENVIRONMENTS, environment_key, version, project_key, archived=archived
        )
        if archived:
            await self._retire_environment(ctx, project_key, environment_key)
        else:
            await self._publish(ctx, project_key, environment_key)
        return environment

    async def create_flag(self, ctx: OrgContext, project_key: str, body: FlagCreate) -> Flag:
        """Create a flag in a live project, with a fresh bucketing salt.

        Args:
            ctx: The request's org context.
            project_key: The project.
            body: The flag to create.

        Returns:
            The created flag.
        """
        await self._live(ctx, _PROJECTS, project_key)
        fields = {**body.model_dump(mode="json"), "project_key": project_key, "salt": secrets.token_hex(_SALT_BYTES)}
        flag = await self._create(ctx, _FLAGS, self._new(_FLAGS, fields), project_key)
        await self._publish_project(ctx, project_key)
        return flag

    async def get_flag(self, ctx: OrgContext, project_key: str, flag_key: str) -> Flag:
        """Read a flag.

        Args:
            ctx: The request's org context.
            project_key: The project.
            flag_key: The flag.

        Returns:
            The flag.
        """
        return await self._get(ctx, _FLAGS, flag_key, project_key)

    async def list_flags(
        self, ctx: OrgContext, project_key: str, *, cursor: str | None, limit: int, include_archived: bool
    ) -> OrgPage[Flag]:
        """Read one page of a project's flags.

        Args:
            ctx: The request's org context.
            project_key: The project.
            cursor: The cursor a previous page returned.
            limit: The most flags to read.
            include_archived: Whether to include archived flags.

        Returns:
            The page.
        """
        await self._get(ctx, _PROJECTS, project_key)
        return await self._page(ctx, _FLAGS, project_key, cursor=cursor, limit=limit, include_archived=include_archived)

    async def list_archived_flags(
        self, ctx: OrgContext, project_key: str, *, cursor: str | None, limit: int
    ) -> OrgPage[Flag]:
        """Read one page of a project's archived flags.

        Stretches of live flags are read past, up to `MAX_ARCHIVED_READS` reads of ``limit``
        flags each. A page may therefore hold fewer than ``limit`` flags, or none, while a
        cursor still follows; only a page without a cursor is the last.

        Args:
            ctx: The request's org context.
            project_key: The project.
            cursor: The cursor a previous page returned.
            limit: The most flags to return.

        Returns:
            The page.
        """
        await self._get(ctx, _PROJECTS, project_key)
        archived: tuple[Flag, ...] = ()
        for _ in range(MAX_ARCHIVED_READS):
            page = await self._page(ctx, _FLAGS, project_key, cursor=cursor, limit=limit, include_archived=True)
            archived = tuple(flag for flag in page.items if flag.archived)
            cursor = page.cursor
            if archived or cursor is None:
                break
        return OrgPage(items=archived, cursor=cursor)

    async def update_flag(self, ctx: OrgContext, project_key: str, flag_key: str, body: FlagUpdate) -> Flag:
        """Update a flag in a live project.

        Variations may change value or grow, never shrink, because stored targeting in every
        environment refers to them by index.

        Args:
            ctx: The request's org context.
            project_key: The project.
            flag_key: The flag.
            body: The update.

        Returns:
            The updated flag.

        Raises:
            InvalidChangeError: When the variations shrink, or disagree with the kind or defaults.
        """
        await self._live(ctx, _PROJECTS, project_key)
        current = await self._live(ctx, _FLAGS, flag_key, project_key)
        self._check_version(current, body.version)
        variations = body.variations if body.variations is not None else current.variations
        defaults = body.defaults if body.defaults is not None else current.defaults
        problems = variation_problems(current.kind, variations, defaults)
        if len(variations) < len(current.variations):
            problems.append(
                (
                    ("variations",),
                    f"Variations may be added or changed but not removed; keep at least {len(current.variations)}.",
                )
            )
        if problems:
            raise InvalidChangeError(problems)
        changes = body.model_dump(mode="json", exclude_unset=True, exclude={VERSION})
        flag = await self._replace(ctx, _FLAGS, current, changes, project_key)
        await self._publish_project(ctx, project_key)
        return flag

    async def set_flag_archived(
        self, ctx: OrgContext, project_key: str, flag_key: str, version: int, *, archived: bool
    ) -> Flag:
        """Archive or restore a flag in a live project.

        Args:
            ctx: The request's org context.
            project_key: The project.
            flag_key: The flag.
            version: The version the caller read.
            archived: Whether to archive or restore it.

        Returns:
            The flag.
        """
        await self._live(ctx, _PROJECTS, project_key)
        flag = await self._set_archived(ctx, _FLAGS, flag_key, version, project_key, archived=archived)
        await self._publish_project(ctx, project_key)
        return flag

    @staticmethod
    def _default_configuration(flag: Flag, environment_key: str) -> FlagEnvironment:
        """The configuration of a flag in an environment where it was never saved.

        Args:
            flag: The flag.
            environment_key: The environment.

        Returns:
            The flag off, serving its default variations, at version 0.
        """
        return FlagEnvironment(
            project_key=flag.project_key,
            environment_key=environment_key,
            flag_key=flag.key,
            on=False,
            targeting=Targeting(
                off_variation=flag.defaults.off_variation,
                fallthrough=Serve(variation=flag.defaults.on_variation),
            ),
            version=0,
            updated_at=None,
        )

    async def get_flag_environment(
        self, ctx: OrgContext, project_key: str, flag_key: str, environment_key: str
    ) -> FlagEnvironment:
        """Read a flag's configuration in one environment.

        Args:
            ctx: The request's org context.
            project_key: The project.
            flag_key: The flag.
            environment_key: The environment.

        Returns:
            The stored configuration, or the flag's defaults when it was never saved.
        """
        _, configuration = await self.get_flag_in_environment(ctx, project_key, flag_key, environment_key)
        return configuration

    async def get_flag_in_environment(
        self, ctx: OrgContext, project_key: str, flag_key: str, environment_key: str
    ) -> tuple[Flag, FlagEnvironment]:
        """Read a flag and its configuration in one environment, with the three reads in parallel.

        Args:
            ctx: The request's org context.
            project_key: The project.
            flag_key: The flag.
            environment_key: The environment.

        Returns:
            The flag, and its stored configuration or its defaults when it was never saved.
        """
        flag, _, item = await asyncio.gather(
            self._get(ctx, _FLAGS, flag_key, project_key),
            self._get(ctx, _ENVIRONMENTS, environment_key, project_key),
            self.table.get(ctx, FLAG_CONFIG, flag_key, project_key, environment_key),
        )
        if item is None:
            return flag, self._default_configuration(flag, environment_key)
        return flag, _StoredConfiguration.model_validate_json(str(item[DOC])).with_targeting(
            Targeting.model_validate_json(str(item[TARGETING]))
        )

    async def put_flag_environment(
        self,
        ctx: OrgContext,
        project_key: str,
        flag_key: str,
        environment_key: str,
        body: FlagEnvironmentUpdate,
    ) -> FlagEnvironment:
        """Replace a flag's configuration in one environment.

        Args:
            ctx: The request's org context.
            project_key: The project.
            flag_key: The flag.
            environment_key: The environment.
            body: The new configuration and the version it replaces.

        Returns:
            The configuration as written, one version on.

        Raises:
            InvalidChangeError: When the targeting refers to a variation the flag does not have.
            VersionConflictError: When the stored version is not the one the caller read.
        """
        await self._live(ctx, _PROJECTS, project_key)
        flag = await self._live(ctx, _FLAGS, flag_key, project_key)
        await self._live(ctx, _ENVIRONMENTS, environment_key, project_key)
        problems = [
            (("targeting", *loc), message) for loc, message in body.targeting.index_problems(len(flag.variations))
        ]
        if problems:
            raise InvalidChangeError(problems)
        stored = await self.table.get(ctx, FLAG_CONFIG, flag_key, project_key, environment_key)
        stored_version = int(str(stored[VERSION])) if stored is not None else 0
        if stored_version != body.version:
            msg = f"Version {body.version} is stale; the current version is {stored_version}. Re-read it and retry."

            raise VersionConflictError(msg)
        state = _StoredConfiguration(
            project_key=project_key,
            environment_key=environment_key,
            flag_key=flag_key,
            on=body.on,
            version=body.version + 1,
            updated_at=self.clock(),
        )
        item: dict[str, object] = {
            DOC: state.model_dump_json(),
            TARGETING: body.targeting.model_dump_json(exclude_none=True),
            VERSION: state.version,
        }
        try:
            await self.table.put(
                ctx, FLAG_CONFIG, flag_key, item, project_key, environment_key, condition=self._expecting(body.version)
            )
        except ConditionFailed as exc:
            msg = f"The flag {flag_key!r} changed in {environment_key!r}; re-read it and retry."

            raise VersionConflictError(msg) from exc
        await self._publish(ctx, project_key, environment_key)
        return state.with_targeting(body.targeting)

    async def _all[R: Resource](self, ctx: OrgContext, kind: _Kind[R], *parts: str) -> list[R]:
        """Read every resource of a kind under one parent, archived ones included.

        Args:
            ctx: The request's org context.
            kind: The resource kind.
            parts: Parent keys in the partition key.

        Returns:
            The resources, in key order.
        """

        async def source(cursor: str | None) -> PageResult[R, str]:
            """Read one page of the kind's resources.

            Args:
                cursor: The cursor to resume from, or `None` for the first page.

            Returns:
                The page and the cursor for the next one.
            """
            page = await self._page(ctx, kind, *parts, cursor=cursor, limit=MAX_QUERY_LIMIT, include_archived=True)
            return PageResult(items=page.items, next_cursor=page.cursor)

        return [resource async for resource in aiter_all(source, reason="completeness-check")]

    async def _configurations(
        self, ctx: OrgContext, project_key: str, environment_key: str
    ) -> dict[str, FlagEnvironment]:
        """Read every saved flag configuration in one environment.

        Args:
            ctx: The request's org context.
            project_key: The project.
            environment_key: The environment.

        Returns:
            The configurations keyed by flag key; flags never configured here are absent.
        """

        async def source(cursor: str | None) -> PageResult[FlagEnvironment, str]:
            """Read one page of the environment's flag configurations.

            Args:
                cursor: The cursor to resume from, or `None` for the first page.

            Returns:
                The page and the cursor for the next one.
            """
            page = await self.table.query(
                ctx, FLAG_CONFIG, parts=(project_key, environment_key), cursor=cursor, limit=MAX_QUERY_LIMIT
            )
            configurations = [
                _StoredConfiguration.model_validate_json(str(item[DOC])).with_targeting(
                    Targeting.model_validate_json(str(item[TARGETING]))
                )
                for item in page.items
            ]
            return PageResult(items=configurations, next_cursor=page.cursor)

        return {
            configuration.flag_key: configuration
            async for configuration in aiter_all(source, reason="completeness-check")
        }

    async def environment_flags(
        self, ctx: OrgContext, project_key: str, environment_key: str
    ) -> list[tuple[Flag, FlagEnvironment]]:
        """Read every flag of a project with its configuration in one environment.

        Args:
            ctx: The request's org context.
            project_key: The project.
            environment_key: The environment.

        Returns:
            Every flag, archived ones included, in key order, each with its stored
            configuration here or its defaults when it was never saved.
        """
        flags, configurations = await asyncio.gather(
            self._all(ctx, _FLAGS, project_key), self._configurations(ctx, project_key, environment_key)
        )
        return [
            (flag, configurations.get(flag.key) or self._default_configuration(flag, environment_key)) for flag in flags
        ]

    async def config_snapshot(
        self, ctx: OrgContext, project_key: str, environment_key: str, variant: SnapshotVariant
    ) -> ConfigSnapshot:
        """Assemble an environment's config snapshot for a server or a client key.

        A client snapshot is hashed under the environment's salt, the one its published copy
        uses, so both carry the same document and ETag.

        Args:
            ctx: The request's org context.
            project_key: The project.
            environment_key: The environment.
            variant: Which keys the snapshot is for.

        Returns:
            The snapshot.
        """
        flags = await self.environment_flags(ctx, project_key, environment_key)
        if variant == "server":
            return environment_snapshot(project_key, environment_key, flags, variant)
        salt = client_hash_salt(ctx.org_id, project_key, environment_key)
        return environment_snapshot(project_key, environment_key, flags, variant, hash_salt=salt)

    async def _stored_tokens(self, ctx: OrgContext, project_key: str, environment_key: str) -> SnapshotTokens | None:
        """Read an environment's snapshot tokens.

        Args:
            ctx: The request's org context.
            project_key: The project.
            environment_key: The environment.

        Returns:
            The tokens, or ``None`` before any have been drawn.
        """
        item = await self.table.get(ctx, SNAPSHOT_TOKENS, environment_key, project_key)
        if item is None:
            return None
        return SnapshotTokens(server=str(item["server"]), client=str(item["client"]))

    async def _tokens(self, ctx: OrgContext, project_key: str, environment_key: str) -> tuple[SnapshotTokens, bool]:
        """Read an environment's snapshot tokens, drawing them on first use.

        Args:
            ctx: The request's org context.
            project_key: The project.
            environment_key: The environment.

        Returns:
            The tokens, and whether this call drew them.
        """
        stored = await self._stored_tokens(ctx, project_key, environment_key)
        if stored is not None:
            return stored, False
        drawn = SnapshotTokens.generate()
        try:
            await self.table.put(
                ctx,
                SNAPSHOT_TOKENS,
                environment_key,
                {"server": drawn.server, "client": drawn.client},
                project_key,
                condition=self._expecting(0),
            )
        except ConditionFailed:
            raced = await self._stored_tokens(ctx, project_key, environment_key)
            if raced is not None:
                return raced, False
            raise
        return drawn, True

    async def snapshot_tokens(self, ctx: OrgContext, project_key: str, environment_key: str) -> SnapshotTokens:
        """Read a live environment's snapshot tokens, drawing and publishing under them on first use.

        An environment whose tokens are drawn here has nothing published under them yet, so it
        is published at once: the CDN path handed to an SDK always has a ``latest.json``.

        Args:
            ctx: The request's org context.
            project_key: The project.
            environment_key: The environment.

        Returns:
            The tokens.
        """
        tokens, drawn = await self._tokens(ctx, project_key, environment_key)
        if drawn and self.publisher.enabled:
            flags = await self.environment_flags(ctx, project_key, environment_key)
            await self.publisher.publish(ctx.org_id, project_key, environment_key, flags, tokens)
        return tokens

    async def rotate_snapshot_token(
        self, ctx: OrgContext, project_key: str, environment_key: str, variant: SnapshotVariant
    ) -> None:
        """Replace one variant's snapshot token and retire the old CDN path.

        The environment is republished under the new token while it and its project are live,
        so SDKs still holding a valid key find the new path through the API and carry on.

        Args:
            ctx: The request's org context.
            project_key: The project.
            environment_key: The environment.
            variant: The variant whose token rotates.
        """
        current = await self._stored_tokens(ctx, project_key, environment_key)
        if current is None:
            return
        rotated = current.rotated(variant)
        try:
            await self.table.put(
                ctx,
                SNAPSHOT_TOKENS,
                environment_key,
                {"server": rotated.server, "client": rotated.client},
                project_key,
                condition=Attr(variant).eq(current.for_variant(variant)),
            )
        except ConditionFailed:
            rotated = await self._stored_tokens(ctx, project_key, environment_key) or rotated
        await self.publisher.retire(ctx.org_id, project_key, environment_key, variant, current.for_variant(variant))
        if self.publisher.enabled and await self._is_live(ctx, project_key, environment_key):
            flags = await self.environment_flags(ctx, project_key, environment_key)
            await self.publisher.publish(ctx.org_id, project_key, environment_key, flags, rotated)

    async def _is_live(self, ctx: OrgContext, project_key: str, environment_key: str) -> bool:
        """Whether an environment and its project both exist and are live.

        Args:
            ctx: The request's org context.
            project_key: The project.
            environment_key: The environment.

        Returns:
            True when neither is missing or archived.
        """
        project, environment = await asyncio.gather(
            self._find(ctx, _PROJECTS, project_key), self._find(ctx, _ENVIRONMENTS, environment_key, project_key)
        )
        return project is not None and environment is not None and not (project.archived or environment.archived)

    async def _retire_environment(self, ctx: OrgContext, project_key: str, environment_key: str) -> None:
        """Rotate both of an environment's snapshot tokens, so its CDN paths stop answering.

        Args:
            ctx: The request's org context.
            project_key: The project.
            environment_key: The environment.
        """
        for variant in SNAPSHOT_VARIANTS:
            await self.rotate_snapshot_token(ctx, project_key, environment_key, variant)

    async def _publish(self, ctx: OrgContext, project_key: str, environment_key: str) -> None:
        """Publish one environment's config snapshots under its tokens, when publishing is enabled.

        Args:
            ctx: The request's org context.
            project_key: The project.
            environment_key: The environment.
        """
        if not self.publisher.enabled:
            return
        flags, (tokens, _) = await asyncio.gather(
            self.environment_flags(ctx, project_key, environment_key), self._tokens(ctx, project_key, environment_key)
        )
        await self.publisher.publish(ctx.org_id, project_key, environment_key, flags, tokens)

    async def _publish_project(self, ctx: OrgContext, project_key: str) -> None:
        """Publish the config snapshots of every live environment of a project, when publishing is enabled.

        Args:
            ctx: The request's org context.
            project_key: The project.
        """
        if not self.publisher.enabled:
            return
        environments = await self._all(ctx, _ENVIRONMENTS, project_key)
        await asyncio.gather(
            *(
                self._publish(ctx, project_key, environment.key)
                for environment in environments
                if not environment.archived
            )
        )


class _StoredConfiguration(BaseModel):
    """The unsealed part of a flag configuration, stored as its ``doc`` attribute.

    Attributes:
        project_key: The project.
        environment_key: The environment.
        flag_key: The flag.
        on: Whether the flag is on.
        version: The configuration's version.
        updated_at: When it last changed.
    """

    project_key: str
    environment_key: str
    flag_key: str
    on: bool
    version: int
    updated_at: datetime

    def with_targeting(self, targeting: Targeting) -> FlagEnvironment:
        """Join the targeting back on.

        Args:
            targeting: The configuration's targeting.

        Returns:
            The full configuration.
        """
        return FlagEnvironment(
            project_key=self.project_key,
            environment_key=self.environment_key,
            flag_key=self.flag_key,
            on=self.on,
            targeting=targeting,
            version=self.version,
            updated_at=self.updated_at,
        )
