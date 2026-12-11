"""Tests for the MCP tools: registration, input validation and error reporting."""

import asyncio

import pytest
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import JsonValue

from flagvane_cli.mcp_server import TOOL_NAMES, FlagvaneTools, build_server
from tests.fakes import FakeFlagvane

VALID: dict[str, dict[str, JsonValue]] = {
    "list_orgs": {},
    "list_projects": {},
    "list_environments": {"project": "web"},
    "list_flags": {"project": "web"},
    "get_flag": {"project": "web", "flag": "checkout"},
    "create_flag": {"project": "web", "key": "beta", "name": "Beta"},
    "update_flag": {"project": "web", "flag": "checkout", "name": "Checkout v2"},
    "archive_flag": {"project": "web", "flag": "checkout"},
    "restore_flag": {"project": "web", "flag": "checkout"},
    "get_flag_config": {"project": "web", "flag": "checkout", "environment": "production"},
    "set_rollout": {"project": "web", "flag": "checkout", "environment": "production", "percentage": 25},
    "toggle_flag": {"project": "web", "flag": "checkout", "environment": "production", "on": True},
    "evaluate_flag": {
        "project": "web",
        "flag": "checkout",
        "environment": "production",
        "context": {"targetingKey": "user-1"},
    },
}
"""Arguments each tool accepts."""

INVALID: list[tuple[str, dict[str, JsonValue]]] = [
    ("list_projects", {"limit": 0}),
    ("list_projects", {"limit": 101}),
    ("list_projects", {"org": ""}),
    ("list_environments", {}),
    ("list_environments", {"project": "-web"}),
    ("list_flags", {"project": "web", "include_archived": "maybe"}),
    ("get_flag", {"project": "web"}),
    ("get_flag", {"project": "web", "flag": "has space"}),
    ("create_flag", {"project": "web", "key": "beta", "name": ""}),
    ("create_flag", {"project": "web", "key": "beta", "name": "Beta", "kind": "color"}),
    ("create_flag", {"project": "web", "key": "x" * 129, "name": "Beta"}),
    ("create_flag", {"project": "web", "key": "beta", "name": "Beta", "on_variation": -1}),
    ("create_flag", {"project": "web", "key": "beta", "name": "Beta", "variations": list(range(101))}),
    ("create_flag", {"project": "web", "key": "beta", "name": "Beta", "tags": ["no spaces allowed"]}),
    ("update_flag", {"project": "web", "flag": "checkout", "tags": list[JsonValue](["ok"] * 51)}),
    ("update_flag", {"project": "web", "flag": "checkout", "description": "d" * 5000}),
    ("archive_flag", {"flag": "checkout"}),
    ("restore_flag", {"project": "web", "flag": ""}),
    ("get_flag_config", {"project": "web", "flag": "checkout"}),
    ("set_rollout", {"project": "web", "flag": "checkout", "environment": "production", "percentage": 101}),
    ("set_rollout", {"project": "web", "flag": "checkout", "environment": "production", "percentage": -1}),
    ("set_rollout", {"project": "web", "flag": "checkout", "environment": "production", "percentage": 1.0001}),
    ("set_rollout", {"project": "web", "flag": "checkout", "environment": "production"}),
    ("toggle_flag", {"project": "web", "flag": "checkout", "environment": "production"}),
    ("evaluate_flag", {"project": "web", "flag": "checkout", "environment": "production", "context": []}),
    (
        "evaluate_flag",
        {
            "project": "web",
            "flag": "checkout",
            "environment": "production",
            "context": {f"a{index}": index for index in range(201)},
        },
    ),
]
"""Arguments each tool must refuse before any request."""


def _server(fake: FakeFlagvane) -> MCPServer:
    """A server over a fake API.

    Args:
        fake: The fake API.

    Returns:
        The server.
    """
    return build_server(FlagvaneTools(fake.api()))


def test_every_verb_is_a_tool() -> None:
    """The server lists exactly the CRUD, rollout, toggle and evaluate tools."""
    tools = asyncio.run(_server(FakeFlagvane()).list_tools())

    assert [tool.name for tool in tools] == list(TOOL_NAMES)
    assert all(tool.description for tool in tools)
    assert set(VALID) == set(TOOL_NAMES)


@pytest.mark.parametrize("name", TOOL_NAMES)
def test_each_tool_accepts_valid_arguments(name: str) -> None:
    """Each tool runs against the API with well-formed arguments."""
    fake = FakeFlagvane()

    asyncio.run(_server(fake).call_tool(name, VALID[name]))

    assert fake.requests


@pytest.mark.parametrize(("name", "arguments"), INVALID)
def test_each_tool_refuses_invalid_arguments_before_any_request(name: str, arguments: dict[str, JsonValue]) -> None:
    """Invalid arguments fail as a tool error, and nothing reaches the API."""
    fake = FakeFlagvane()

    with pytest.raises(ToolError):
        asyncio.run(_server(fake).call_tool(name, arguments))

    assert fake.requests == []


def test_api_failures_reach_the_client_with_a_hint() -> None:
    """A refused request comes back as a tool error carrying the API's message and a hint."""
    with pytest.raises(ToolError) as caught:
        asyncio.run(_server(FakeFlagvane()).call_tool("get_flag", {"project": "web", "flag": "missing"}))

    assert "'missing' was not found" in str(caught.value)
    assert "Hint:" in str(caught.value)


def test_set_rollout_saves_the_split() -> None:
    """set_rollout writes a rollout of the on and off variations."""
    fake = FakeFlagvane()

    asyncio.run(_server(fake).call_tool("set_rollout", VALID["set_rollout"]))

    assert fake.config("checkout", "production")["targeting"] == {
        "fallthrough": {
            "rollout": {"variations": [{"variation": 0, "weight": 25_000}, {"variation": 1, "weight": 75_000}]}
        },
        "targets": [],
        "rules": [],
        "prerequisites": [],
    }


def test_create_flag_wraps_each_variation_value() -> None:
    """Variation values passed to create_flag become variation objects."""
    fake = FakeFlagvane()
    arguments: dict[str, JsonValue] = {
        "project": "web",
        "key": "theme",
        "name": "Theme",
        "kind": "string",
        "variations": ["light", "dark"],
    }

    asyncio.run(_server(fake).call_tool("create_flag", arguments))

    assert fake.flags["theme"]["variations"] == [{"value": "light"}, {"value": "dark"}]


def test_default_org_is_used_when_a_tool_names_none() -> None:
    """The server's default org resolves for every tool."""
    fake = FakeFlagvane()
    fake.memberships.append({"org_id": "org_2", "slug": "beta", "name": "Beta", "role": "viewer"})
    server = build_server(FlagvaneTools(fake.api(), default_org="beta"))

    asyncio.run(server.call_tool("list_flags", {"project": "web"}))

    assert fake.requests[-1].url.path.startswith("/v1/orgs/org_2/")
