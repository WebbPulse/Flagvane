"""The ``flagvane`` command: sign in, manage flags, and serve the MCP server.

    flagvane login
    flagvane flags list web
    flagvane flags create web new-checkout --name "New checkout"
    flagvane flags rollout web new-checkout production 25
    flagvane flags toggle web new-checkout production --on
    flagvane flags evaluate web new-checkout production --context '{"targetingKey": "user-1"}'
    flagvane mcp

Every command takes ``--json`` for machine-readable output. A failure prints the API's message
and a hint to stderr and exits 1; a usage error exits 2.
"""

import argparse
import json
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import IO, Final, NoReturn, Protocol

import httpx
from pydantic import BaseModel, JsonValue, TypeAdapter
from webbpulse.device_login import DeviceLoginError

from flagvane_cli import operations
from flagvane_cli.auth import ORG_ENV, Endpoint, device_login, environment, resolve_endpoint, token_provider
from flagvane_cli.client import FlagEnvironment, FlagvaneApi, Json
from flagvane_cli.errors import FlagvaneError
from flagvane_cli.inputs import (
    CONTEXT,
    DESCRIPTION,
    JSON_VALUE,
    KEY,
    LIMIT,
    NAME,
    PERCENTAGE,
    TAGS,
    FlagKind,
    validate,
)
from flagvane_cli.mcp_server import FlagvaneTools, build_server

EXIT_OK: Final = 0
"""The command succeeded."""

EXIT_FAILED: Final = 1
"""The command failed; stderr says why and what to do."""

EXIT_USAGE: Final = 2
"""The command line was not valid."""

FLAG_KINDS: Final[tuple[FlagKind, ...]] = ("boolean", "string", "number", "json")
"""The kinds ``flags create --kind`` accepts."""

type Output = Json | list[Json]
"""What a command prints."""


class _Parser(argparse.ArgumentParser):
    """An argument parser that raises instead of exiting, so `main` owns the exit code."""

    def error(self, message: str) -> NoReturn:
        """Raise a usage error.

        Args:
            message: What was wrong with the command line.

        Raises:
            UsageError: Always.
        """
        raise UsageError(self.prog, message)


class UsageError(Exception):
    """A command line that does not parse."""

    def __init__(self, prog: str, message: str) -> None:
        """Name the command and what was wrong.

        Args:
            prog: The command, such as ``flagvane flags``.
            message: What was wrong with its arguments.
        """
        super().__init__(f"{prog}: {message}")


@dataclass(frozen=True, slots=True)
class Io:
    """Where a command reads and writes, and what it reads its settings from.

    Attributes:
        stdout: Where results go.
        stderr: Where progress and failures go.
        environ: The process environment.
    """

    stdout: IO[str]
    stderr: IO[str]
    environ: Mapping[str, str]


type ApiFactory = Callable[[Endpoint, Mapping[str, str]], FlagvaneApi]
"""Builds the API client for an endpoint and environment; a seam for tests."""


def default_api(endpoint: Endpoint, environ: Mapping[str, str]) -> FlagvaneApi:
    """The API client for an endpoint, signed in through FLAGVANE_TOKEN or the device login.

    Args:
        endpoint: The API and issuer.
        environ: The process environment.

    Returns:
        The client.
    """
    return FlagvaneApi(endpoint.api_url, token_provider(endpoint, environ))


def _add_target(parser: argparse.ArgumentParser, *, environment: bool = False) -> None:
    """Add the project and flag positionals, and the environment one when asked.

    Args:
        parser: The command's parser.
        environment: Whether the command acts in one environment.
    """
    parser.add_argument("project", help="the project key")
    parser.add_argument("flag", help="the flag key")
    if environment:
        parser.add_argument("environment", help="the environment key, such as production")


def _add_paging(parser: argparse.ArgumentParser) -> None:
    """Add ``--cursor`` and ``--limit``.

    Args:
        parser: The command's parser.
    """
    parser.add_argument("--cursor", help="the cursor a previous page printed")
    parser.add_argument("--limit", type=int, default=50, help="the page size, 1 to 100 (default 50)")


def _common() -> _Parser:
    """The options every command takes.

    Returns:
        A parent parser holding them.
    """
    common = _Parser(add_help=False)
    common.add_argument("--api-url", help="the Flagvane API base URL (default: $FLAGVANE_API_URL)")
    common.add_argument("--org", help="the org id or slug (default: $FLAGVANE_ORG, or your only org)")
    common.add_argument("--json", action="store_true", dest="as_json", help="print JSON")
    return common


class Commands(Protocol):
    """The subcommand registry of a parser."""

    def add_parser(self, name: str, *, parents: Sequence[_Parser], help: str) -> _Parser:  # noqa: A002
        """Add a subcommand.

        Args:
            name: The subcommand's name.
            parents: Parsers whose options it inherits.
            help: Its one-line help.

        Returns:
            The subcommand's parser.
        """
        ...


def _add_session_commands(commands: Commands, common: _Parser) -> None:
    """Add ``login``, ``logout``, ``status`` and ``mcp``.

    Args:
        commands: The top-level subcommands.
        common: The options every command takes.
    """
    login = commands.add_parser("login", parents=[common], help="sign in through your browser")
    login.add_argument("--scope", action="append", default=[], help="a scope to request, repeatable")
    commands.add_parser("logout", parents=[common], help="end the session and forget it")
    commands.add_parser("status", parents=[common], help="show whether you are signed in")
    commands.add_parser("mcp", parents=[common], help="serve the Flagvane MCP server over stdio")


def _add_listing_commands(commands: Commands, common: _Parser) -> None:
    """Add ``orgs list``, ``projects list`` and ``environments list``.

    Args:
        commands: The top-level subcommands.
        common: The options every command takes.
    """
    orgs = commands.add_parser("orgs", parents=[common], help="the orgs you belong to")
    orgs_commands = orgs.add_subparsers(dest="action", required=True, parser_class=_Parser)
    orgs_commands.add_parser("list", parents=[common], help="list your orgs")

    projects = commands.add_parser("projects", parents=[common], help="projects")
    projects_commands = projects.add_subparsers(dest="action", required=True, parser_class=_Parser)
    _add_paging(projects_commands.add_parser("list", parents=[common], help="list live projects"))

    environments = commands.add_parser("environments", parents=[common], help="environments")
    environments_commands = environments.add_subparsers(dest="action", required=True, parser_class=_Parser)
    environments_list = environments_commands.add_parser("list", parents=[common], help="list live environments")
    environments_list.add_argument("project", help="the project key")
    _add_paging(environments_list)


def _add_flag_definition_commands(flags: Commands, common: _Parser) -> None:
    """Add the ``flags`` commands that read and change a flag's definition.

    Args:
        flags: The ``flags`` subcommands.
        common: The options every command takes.
    """
    flags_list = flags.add_parser("list", parents=[common], help="list a project's flags")
    flags_list.add_argument("project", help="the project key")
    flags_list.add_argument("--include-archived", action="store_true", help="list archived flags too")
    _add_paging(flags_list)

    _add_target(flags.add_parser("get", parents=[common], help="read a flag"))

    create = flags.add_parser("create", parents=[common], help="create a flag, off everywhere")
    _add_target(create)
    create.add_argument("--name", required=True, help="the flag's name")
    create.add_argument("--kind", choices=FLAG_KINDS, default="boolean", help="the type of value it serves")
    create.add_argument(
        "--variation",
        action="append",
        default=[],
        help="a JSON value it can serve, repeatable, in order; omit for a boolean flag's true and false",
    )
    create.add_argument("--on-variation", type=int, default=0, help="the variation index served while on")
    create.add_argument("--off-variation", type=int, default=1, help="the variation index served while off")
    create.add_argument("--description", default="", help="the flag's description")
    create.add_argument("--tag", action="append", default=[], help="a tag, repeatable")
    create.add_argument("--client-side", action="store_true", help="let client SDK keys read it")

    update = flags.add_parser("update", parents=[common], help="change a flag's name, description or tags")
    _add_target(update)
    update.add_argument("--name", help="the new name")
    update.add_argument("--description", help="the new description")
    update.add_argument("--tag", action="append", help="a tag, repeatable, replacing the old tags")
    update.add_argument(
        "--client-side", action=argparse.BooleanOptionalAction, default=None, help="let client SDK keys read it"
    )

    _add_target(flags.add_parser("archive", parents=[common], help="archive a flag"))
    _add_target(flags.add_parser("restore", parents=[common], help="restore an archived flag"))


def _add_flag_environment_commands(flags: Commands, common: _Parser) -> None:
    """Add the ``flags`` commands that act in one environment.

    Args:
        flags: The ``flags`` subcommands.
        common: The options every command takes.
    """
    _add_target(
        flags.add_parser("config", parents=[common], help="read a flag's state in an environment"),
        environment=True,
    )

    rollout = flags.add_parser("rollout", parents=[common], help="serve the on variation to a percentage of contexts")
    _add_target(rollout, environment=True)
    rollout.add_argument("percentage", help="0 to 100, at most three decimal places")

    toggle = flags.add_parser("toggle", parents=[common], help="turn a flag on or off in an environment")
    _add_target(toggle, environment=True)
    state = toggle.add_mutually_exclusive_group(required=True)
    state.add_argument("--on", action="store_true", dest="on", default=None, help="turn it on")
    state.add_argument("--off", action="store_false", dest="on", default=None, help="turn it off")

    evaluate = flags.add_parser("evaluate", parents=[common], help="evaluate a flag for a context")
    _add_target(evaluate, environment=True)
    evaluate.add_argument(
        "--context", default="{}", help='the evaluation context as JSON, such as \'{"targetingKey": "user-1"}\''
    )


def build_parser() -> argparse.ArgumentParser:
    """Build the command line parser.

    Returns:
        The parser.
    """
    common = _common()
    parser = _Parser(prog="flagvane", description="Manage Flagvane feature flags.", parents=[common])
    commands = parser.add_subparsers(dest="command", required=True, parser_class=_Parser)
    _add_session_commands(commands, common)
    _add_listing_commands(commands, common)
    flags = commands.add_parser("flags", parents=[common], help="flags")
    flags_commands = flags.add_subparsers(dest="action", required=True, parser_class=_Parser)
    _add_flag_definition_commands(flags_commands, common)
    _add_flag_environment_commands(flags_commands, common)
    return parser


def _plain(value: BaseModel) -> Json:
    """A response model as plain JSON.

    Args:
        value: The model.

    Returns:
        Its JSON form.
    """
    return value.model_dump(mode="json")


def _parse_json(text: str, what: str) -> JsonValue:
    """Decode a JSON argument.

    Args:
        text: The argument.
        what: Which argument, for the message.

    Returns:
        The decoded value.

    Raises:
        FlagvaneError: When it is not JSON.
    """
    try:
        decoded: object = json.loads(text)
    except json.JSONDecodeError as exc:
        msg = f"{what} is not valid JSON: {exc.msg}."
        raise FlagvaneError(msg, f"Quote {what} as JSON, such as '\"blue\"' for a string.") from exc
    return validate(JSON_VALUE, decoded, what)


def _keys(args: argparse.Namespace, *, environment: bool = False) -> tuple[str, str, str]:
    """The validated project, flag and environment keys of a command.

    Args:
        args: The parsed command line.
        environment: Whether the command names an environment.

    Returns:
        The project, the flag and the environment, which is empty when not named.
    """
    project = validate(KEY, args.project, "the project key")
    flag = validate(KEY, args.flag, "the flag key")
    env = validate(KEY, args.environment, "the environment key") if environment else ""
    return project, flag, env


def _new_flag(args: argparse.Namespace) -> operations.NewFlag:
    """The flag ``flags create`` describes.

    Args:
        args: The parsed command line.

    Returns:
        The new flag.
    """
    project_flag = _keys(args)
    variations = tuple(
        {"value": _parse_json(text, f"--variation {index}")} for index, text in enumerate(args.variation)
    )
    return operations.NewFlag(
        key=project_flag[1],
        name=validate(NAME, args.name, "--name"),
        kind=args.kind,
        variations=variations,
        on_variation=args.on_variation,
        off_variation=args.off_variation,
        description=validate(DESCRIPTION, args.description, "--description"),
        tags=tuple(validate(TAGS, args.tag, "--tag")),
        client_side=args.client_side,
    )


def _flag_changes(args: argparse.Namespace) -> Json:
    """The fields ``flags update`` changes.

    Args:
        args: The parsed command line.

    Returns:
        The changed fields only.
    """
    changes: Json = {}
    if args.name is not None:
        changes["name"] = validate(NAME, args.name, "--name")
    if args.description is not None:
        changes["description"] = validate(DESCRIPTION, args.description, "--description")
    if args.tag is not None:
        changes["tags"] = list(validate(TAGS, args.tag, "--tag"))
    if args.client_side is not None:
        changes["client_side"] = args.client_side
    return changes


def _page_args(args: argparse.Namespace) -> tuple[str | None, int]:
    """The validated cursor and page size of a list command.

    Args:
        args: The parsed command line.

    Returns:
        The cursor and the limit.
    """
    return args.cursor, validate(LIMIT, args.limit, "--limit")


_STRINGS: Final = TypeAdapter(list[str])
"""Validates a list of strings."""


def _flags(api: FlagvaneApi, org_id: str, args: argparse.Namespace) -> Output:  # noqa: PLR0911
    """Run a ``flags`` command.

    Args:
        api: The management API.
        org_id: The org's id.
        args: The parsed command line.

    Returns:
        What to print.
    """
    action: str = args.action
    if action == "list":
        cursor, limit = _page_args(args)
        project = validate(KEY, args.project, "the project key")
        return _plain(
            api.list_flags(org_id, project, cursor=cursor, limit=limit, include_archived=args.include_archived)
        )
    if action == "create":
        project = validate(KEY, args.project, "the project key")
        return _plain(operations.create_flag(api, org_id, project, _new_flag(args)))
    if action in {"config", "rollout", "toggle", "evaluate"}:
        return _flag_environment(api, org_id, args)
    project, flag, _ = _keys(args)
    ref = operations.FlagRef(org_id=org_id, project=project, flag=flag)
    if action == "get":
        return _plain(api.get_flag(org_id, project, flag))
    if action == "update":
        return _plain(operations.update_flag(api, ref, _flag_changes(args)))
    if action == "archive":
        return _plain(operations.archive_flag(api, ref))
    return _plain(operations.restore_flag(api, ref))


def _flag_environment(api: FlagvaneApi, org_id: str, args: argparse.Namespace) -> Output:
    """Run a ``flags`` command that acts in one environment.

    Args:
        api: The management API.
        org_id: The org's id.
        args: The parsed command line.

    Returns:
        What to print.
    """
    project, flag, env = _keys(args, environment=True)
    ref = operations.FlagRef(org_id=org_id, project=project, flag=flag)
    action: str = args.action
    saved: FlagEnvironment
    if action == "evaluate":
        context = validate(CONTEXT, _parse_json(args.context, "--context"), "--context")
        return _plain(operations.evaluate_flag(api, ref, env, context))
    if action == "rollout":
        try:
            raw = float(args.percentage)
        except ValueError as exc:
            msg = f"The percentage {args.percentage!r} is not a number."
            raise FlagvaneError(msg, "Give a number from 0 to 100, such as 25 or 12.5.") from exc
        percentage = validate(PERCENTAGE, raw, "the percentage")
        saved = operations.set_rollout(api, ref, env, percentage)
    elif action == "toggle":
        saved = operations.toggle_flag(api, ref, env, on=args.on)
    else:
        saved = api.get_flag_environment(org_id, project, flag, env)
    return _plain(saved)


def _run_command(api: FlagvaneApi, args: argparse.Namespace, environ: Mapping[str, str]) -> Output:
    """Run a command that talks to the management API.

    Args:
        api: The management API.
        args: The parsed command line.
        environ: The process environment.

    Returns:
        What to print.
    """
    if args.command == "orgs":
        return [_plain(membership) for membership in api.list_orgs()]
    org_id = operations.resolve_org(api, args.org or environ.get(ORG_ENV) or None)
    if args.command == "projects":
        cursor, limit = _page_args(args)
        return _plain(api.list_projects(org_id, cursor=cursor, limit=limit))
    if args.command == "environments":
        cursor, limit = _page_args(args)
        project = validate(KEY, args.project, "the project key")
        return _plain(api.list_environments(org_id, project, cursor=cursor, limit=limit))
    return _flags(api, org_id, args)


def _human(output: Output) -> str:
    """Render a result for a person.

    Args:
        output: The result.

    Returns:
        One line per item for a list or a page, else the object as indented JSON.
    """
    items: list[JsonValue] | None = None
    cursor: JsonValue = None
    if isinstance(output, list):
        items = list(output)
    elif isinstance(output.get("items"), list):
        page_items = output["items"]
        items = list(page_items) if isinstance(page_items, list) else []
        cursor = output.get("cursor")
    if items is None:
        return json.dumps(output, indent=2, sort_keys=True)
    lines: list[str] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        label = item.get("key") or item.get("slug") or item.get("org_id") or ""
        name = item.get("name") or ""
        extra = " (archived)" if item.get("archived") is True else ""
        role = f" [{item['role']}]" if isinstance(item.get("role"), str) else ""
        lines.append(f"{label}\t{name}{role}{extra}")
    if not lines:
        lines.append("(none)")
    if isinstance(cursor, str):
        lines.append(f"More: --cursor {cursor}")
    return "\n".join(lines)


def _session(args: argparse.Namespace, io: Io) -> int:
    """Run ``login``, ``logout`` or ``status``.

    Args:
        args: The parsed command line.
        io: Where to read and write.

    Returns:
        The exit code.
    """
    endpoint = resolve_endpoint(args.api_url, io.environ)
    client = device_login(endpoint, out=io.stderr)
    output: Json
    try:
        if args.command == "login":
            scopes = validate(_STRINGS, args.scope, "--scope")
            session = client.login(scopes)
            output = {"signed_in": True, "issuer": session.issuer, "scope": session.scope}
        elif args.command == "logout":
            result = client.logout()
            output = {"had_session": result.had_session, "revoked": result.revoked}
        else:
            stored = client.stored()
            output = {"signed_in": stored is not None, "issuer": endpoint.issuer}
            if stored is not None:
                output["scope"] = stored.scope
                output["refresh_expires_at"] = stored.refresh_expires_at
    except DeviceLoginError as exc:
        raise FlagvaneError(str(exc), "Check FLAGVANE_API_URL, then run `flagvane login` again.") from exc
    except httpx.HTTPError as exc:
        msg = f"Could not reach {endpoint.issuer}: {type(exc).__name__}."
        raise FlagvaneError(msg, "Check FLAGVANE_API_URL and your network, then try again.") from exc
    io.stdout.write(json.dumps(output, indent=2 if not args.as_json else None, sort_keys=True) + "\n")
    return EXIT_OK


def _serve_mcp(args: argparse.Namespace, io: Io, api_factory: ApiFactory) -> int:
    """Run the MCP server over stdio until the client disconnects.

    Args:
        args: The parsed command line.
        io: Where to read and write.
        api_factory: Builds the API client.

    Returns:
        The exit code.
    """
    endpoint = resolve_endpoint(args.api_url, io.environ)
    with api_factory(endpoint, io.environ) as api:
        build_server(FlagvaneTools(api, args.org or io.environ.get(ORG_ENV) or None)).run("stdio")
    return EXIT_OK


def main(
    argv: Sequence[str] | None = None,
    *,
    io: Io | None = None,
    api_factory: ApiFactory = default_api,
) -> int:
    """Run the ``flagvane`` command.

    Args:
        argv: The arguments after the program name, defaulting to the process's.
        io: Where to read and write, defaulting to the process's streams and environment.
        api_factory: Builds the API client; a seam for tests.

    Returns:
        The exit code: 0 on success, 1 on a failure, 2 on a usage error.
    """
    resolved_io = io or Io(stdout=sys.stdout, stderr=sys.stderr, environ=environment())
    try:
        args = build_parser().parse_args(argv)
    except UsageError as exc:
        resolved_io.stderr.write(f"{exc}\n")
        return EXIT_USAGE
    try:
        if args.command in {"login", "logout", "status"}:
            return _session(args, resolved_io)
        if args.command == "mcp":
            return _serve_mcp(args, resolved_io, api_factory)
        endpoint = resolve_endpoint(args.api_url, resolved_io.environ)
        with api_factory(endpoint, resolved_io.environ) as api:
            output = _run_command(api, args, resolved_io.environ)
    except FlagvaneError as exc:
        resolved_io.stderr.write(f"error: {exc.message}\nhint: {exc.hint}\n")
        return EXIT_FAILED
    text = json.dumps(output, indent=2, sort_keys=True) if args.as_json else _human(output)
    resolved_io.stdout.write(f"{text}\n")
    return EXIT_OK


def run() -> None:
    """The console script entry point.

    Raises:
        SystemExit: Always, with `main`'s exit code.
    """
    raise SystemExit(main())
