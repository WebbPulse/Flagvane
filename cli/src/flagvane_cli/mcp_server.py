"""The Flagvane MCP server: the CLI's verbs as MCP tools over stdio.

Run it with ``flagvane mcp``. It signs in the same way the CLI does, through FLAGVANE_TOKEN or
the device login `flagvane login` stored, so an agent never handles a credential. Every tool
validates its arguments against the API's limits before any request, and a failure comes back
as a tool error carrying the API's message and a hint.
"""

import functools
from collections.abc import Callable
from importlib.metadata import version
from typing import Annotated, Final

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel, Field, JsonValue

from flagvane_cli import operations
from flagvane_cli.client import FlagvaneApi, Json
from flagvane_cli.errors import FlagvaneError
from flagvane_cli.inputs import (
    MAX_VARIATIONS,
    Context,
    Cursor,
    Description,
    FlagKind,
    Key,
    Limit,
    Name,
    OrgRef,
    Percentage,
    Tags,
    VariationIndex,
)

SERVER_NAME: Final = "flagvane"
"""The name the server reports."""

INSTRUCTIONS: Final = (
    "Manage Flagvane feature flags. Keys name projects, environments and flags. Pass `org` as an "
    "org id or slug when you belong to several orgs; list them with list_orgs. Writes read the "
    "current version themselves, so no tool takes a version. set_rollout changes only who the "
    "flag serves while on; toggle_flag turns it on or off."
)
"""What the server tells a client about using it."""

OrgArg = Annotated[OrgRef | None, Field(description="The org id or slug; omit when you belong to one org.")]
ProjectArg = Annotated[Key, Field(description="The project key.")]
EnvironmentArg = Annotated[Key, Field(description="The environment key, such as production.")]
FlagArg = Annotated[Key, Field(description="The flag key.")]


def _plain(model: BaseModel) -> Json:
    """A response model as plain JSON.

    Args:
        model: The model.

    Returns:
        Its JSON form, unknown fields included.
    """
    return model.model_dump(mode="json")


class FlagvaneTools:
    """The tools, bound to one API client and an optional default org."""

    def __init__(self, api: FlagvaneApi, default_org: str | None = None) -> None:
        """Bind the tools.

        Args:
            api: The management API.
            default_org: The org used when a tool names none, by id or slug.
        """
        self._api = api
        self._default_org = default_org

    def _org(self, org: str | None) -> str:
        """The id of the org a tool acts in.

        Args:
            org: The org the tool was given.

        Returns:
            The org's id.
        """
        return operations.resolve_org(self._api, org or self._default_org)

    def _ref(self, org: str | None, project: str, flag: str) -> operations.FlagRef:
        """The flag a tool acts on.

        Args:
            org: The org the tool was given.
            project: The project's key.
            flag: The flag's key.

        Returns:
            The flag, with its org resolved to an id.
        """
        return operations.FlagRef(org_id=self._org(org), project=project, flag=flag)

    def list_orgs(self) -> list[Json]:
        """List the orgs you belong to, with your role in each.

        Returns:
            Each org's id, slug, name and your role.
        """
        return [_plain(membership) for membership in self._api.list_orgs()]

    def list_projects(self, org: OrgArg = None, cursor: Cursor | None = None, limit: Limit = 50) -> Json:
        """List an org's live projects.

        Args:
            org: The org.
            cursor: The cursor of the previous page.
            limit: The page size.

        Returns:
            The page and the cursor of the next one.
        """
        return _plain(self._api.list_projects(self._org(org), cursor=cursor, limit=limit))

    def list_environments(
        self, project: ProjectArg, org: OrgArg = None, cursor: Cursor | None = None, limit: Limit = 50
    ) -> Json:
        """List a project's live environments.

        Args:
            project: The project.
            org: The org.
            cursor: The cursor of the previous page.
            limit: The page size.

        Returns:
            The page and the cursor of the next one.
        """
        return _plain(self._api.list_environments(self._org(org), project, cursor=cursor, limit=limit))

    def list_flags(
        self,
        project: ProjectArg,
        org: OrgArg = None,
        cursor: Cursor | None = None,
        limit: Limit = 50,
        *,
        include_archived: bool = False,
    ) -> Json:
        """List a project's flags.

        Args:
            project: The project.
            org: The org.
            cursor: The cursor of the previous page.
            limit: The page size.
            include_archived: Whether archived flags are listed too.

        Returns:
            The page and the cursor of the next one.
        """
        page = self._api.list_flags(
            self._org(org), project, cursor=cursor, limit=limit, include_archived=include_archived
        )
        return _plain(page)

    def get_flag(self, project: ProjectArg, flag: FlagArg, org: OrgArg = None) -> Json:
        """Read a flag's definition: kind, variations, defaults and tags.

        Args:
            project: The project.
            flag: The flag.
            org: The org.

        Returns:
            The flag.
        """
        return _plain(self._api.get_flag(self._org(org), project, flag))

    def create_flag(  # noqa: PLR0913
        self,
        project: ProjectArg,
        key: Annotated[Key, Field(description="The new flag's key.")],
        name: Name,
        *,
        kind: FlagKind = "boolean",
        variations: Annotated[
            list[JsonValue],
            Field(
                max_length=MAX_VARIATIONS,
                description="The values it can serve, in order. Omit for a boolean flag to get true and false.",
            ),
        ]
        | None = None,
        on_variation: VariationIndex = 0,
        off_variation: VariationIndex = 1,
        description: Description = "",
        tags: Tags | None = None,
        org: OrgArg = None,
        client_side: bool = False,
    ) -> Json:
        """Create a flag in a project. It starts off in every environment.

        Args:
            project: The project.
            key: The flag's key.
            name: Its name.
            kind: The type of value it serves.
            variations: Its values; empty for a boolean flag's true and false.
            on_variation: The variation index served while on, before any targeting is saved.
            off_variation: The variation index served while off.
            description: Its description.
            tags: Its tags.
            org: The org.
            client_side: Whether client SDK keys may read it.

        Returns:
            The created flag.
        """
        new = operations.NewFlag(
            key=key,
            name=name,
            kind=kind,
            variations=tuple({"value": value} for value in variations or ()),
            on_variation=on_variation,
            off_variation=off_variation,
            description=description,
            tags=tuple(tags or ()),
            client_side=client_side,
        )
        return _plain(operations.create_flag(self._api, self._org(org), project, new))

    def update_flag(  # noqa: PLR0913
        self,
        project: ProjectArg,
        flag: FlagArg,
        *,
        name: Name | None = None,
        description: Description | None = None,
        tags: Tags | None = None,
        org: OrgArg = None,
        client_side: bool | None = None,
    ) -> Json:
        """Change a flag's name, description, tags or client-side setting. Omitted fields keep their value.

        Args:
            project: The project.
            flag: The flag.
            name: The new name.
            description: The new description.
            tags: The new tags, replacing the old ones.
            org: The org.
            client_side: Whether client SDK keys may read it.

        Returns:
            The updated flag.
        """
        changes: Json = {}
        if name is not None:
            changes["name"] = name
        if description is not None:
            changes["description"] = description
        if tags is not None:
            changes["tags"] = list(tags)
        if client_side is not None:
            changes["client_side"] = client_side
        return _plain(operations.update_flag(self._api, self._ref(org, project, flag), changes))

    def archive_flag(self, project: ProjectArg, flag: FlagArg, org: OrgArg = None) -> Json:
        """Archive a flag. SDKs stop seeing it; restore_flag brings it back.

        Args:
            project: The project.
            flag: The flag.
            org: The org.

        Returns:
            The archived flag.
        """
        return _plain(operations.archive_flag(self._api, self._ref(org, project, flag)))

    def restore_flag(self, project: ProjectArg, flag: FlagArg, org: OrgArg = None) -> Json:
        """Restore an archived flag.

        Args:
            project: The project.
            flag: The flag.
            org: The org.

        Returns:
            The restored flag.
        """
        return _plain(operations.restore_flag(self._api, self._ref(org, project, flag)))

    def get_flag_config(
        self, project: ProjectArg, flag: FlagArg, environment: EnvironmentArg, org: OrgArg = None
    ) -> Json:
        """Read whether a flag is on in an environment and how it targets.

        Args:
            project: The project.
            flag: The flag.
            environment: The environment.
            org: The org.

        Returns:
            The flag's configuration in the environment.
        """
        return _plain(self._api.get_flag_environment(self._org(org), project, flag, environment))

    def set_rollout(
        self,
        project: ProjectArg,
        flag: FlagArg,
        environment: EnvironmentArg,
        percentage: Annotated[Percentage, Field(description="0 to 100, at most three decimal places.")],
        org: OrgArg = None,
    ) -> Json:
        """Serve the flag's on variation to a percentage of contexts in an environment, the rest its off variation.

        Only the fallthrough changes; targets, rules and the on/off state stay as they are.

        Args:
            project: The project.
            flag: The flag.
            environment: The environment.
            percentage: The share served the on variation.
            org: The org.

        Returns:
            The flag's configuration as saved.
        """
        saved = operations.set_rollout(self._api, self._ref(org, project, flag), environment, percentage)
        return _plain(saved)

    def toggle_flag(
        self,
        project: ProjectArg,
        flag: FlagArg,
        environment: EnvironmentArg,
        org: OrgArg = None,
        *,
        on: bool,
    ) -> Json:
        """Turn a flag on or off in an environment, keeping its targeting.

        Args:
            project: The project.
            flag: The flag.
            environment: The environment.
            org: The org.
            on: Whether the flag should be on.

        Returns:
            The flag's configuration as saved.
        """
        return _plain(operations.toggle_flag(self._api, self._ref(org, project, flag), environment, on=on))

    def evaluate_flag(
        self,
        project: ProjectArg,
        environment: EnvironmentArg,
        flag: FlagArg,
        context: Annotated[Context, Field(description='The evaluation context, such as {"targetingKey": "user-1"}.')],
        org: OrgArg = None,
    ) -> Json:
        """Evaluate what a flag serves a context in an environment.

        Args:
            project: The project.
            environment: The environment.
            flag: The flag.
            context: The evaluation context.
            org: The org.

        Returns:
            The served value, variation index, reason and configuration version.
        """
        return _plain(operations.evaluate_flag(self._api, self._ref(org, project, flag), environment, context))


def _reporting[**P, R](tool: Callable[P, R]) -> Callable[P, R]:
    """Wrap a tool so a Flagvane failure reaches the client as a tool error with its hint.

    Args:
        tool: The tool.

    Returns:
        The wrapped tool, with the same signature and docstring.
    """

    @functools.wraps(tool)
    def wrapped(*args: P.args, **kwargs: P.kwargs) -> R:
        """Run the tool, reporting a Flagvane failure as a tool error.

        Args:
            *args: The tool's positional arguments.
            **kwargs: The tool's keyword arguments.

        Returns:
            The tool's result.

        Raises:
            ToolError: When the tool fails with a `FlagvaneError`.
        """
        try:
            return tool(*args, **kwargs)
        except FlagvaneError as exc:
            raise ToolError(str(exc)) from exc

    return wrapped


TOOL_NAMES: Final = (
    "list_orgs",
    "list_projects",
    "list_environments",
    "list_flags",
    "get_flag",
    "create_flag",
    "update_flag",
    "archive_flag",
    "restore_flag",
    "get_flag_config",
    "set_rollout",
    "toggle_flag",
    "evaluate_flag",
)
"""Every tool the server registers, in the order it lists them."""


def build_server(tools: FlagvaneTools) -> MCPServer:
    """Build the MCP server over a set of bound tools.

    Args:
        tools: The tools.

    Returns:
        The server, ready to run.
    """
    server: MCPServer = MCPServer(SERVER_NAME, version=version("flagvane-cli"), instructions=INSTRUCTIONS)
    for name in TOOL_NAMES:
        server.tool(name=name)(_reporting(getattr(tools, name)))
    return server
