"""An in-memory Flagvane management API served through `httpx.MockTransport`."""

import json
import re
from dataclasses import dataclass, field
from typing import Final

import httpx
from pydantic import JsonValue

from flagvane_cli.client import FlagvaneApi, Json

BASE_URL: Final = "https://api.flagvane.test"
"""Where the fake API answers."""

BEARER: Final = "test-access-token"
"""The only bearer token the fake API accepts."""

ORG_ID: Final = "org_1"
"""The id of the caller's org."""

ORG_SLUG: Final = "acme"
"""The slug of the caller's org."""

_LIST_PATH: Final = re.compile(r"^/v1/orgs/[^/]+/projects(?:/[^/]+/environments)?$")
_FLAG_PATH: Final = re.compile(r"^/v1/orgs/(?P<org>[^/]+)/projects/(?P<project>[^/]+)/flags(?:/(?P<flag>[^/]+))?$")
_FLAG_ACTION_PATH: Final = re.compile(
    r"^/v1/orgs/[^/]+/projects/[^/]+/flags/(?P<flag>[^/]+)/(?P<action>archive|restore)$"
)
_FLAG_ENVIRONMENT_PATH: Final = re.compile(
    r"^/v1/orgs/[^/]+/projects/(?P<project>[^/]+)/flags/(?P<flag>[^/]+)/environments/(?P<environment>[^/]+)$"
)
_EVALUATE_PATH: Final = re.compile(r"^/v1/orgs/[^/]+/projects/[^/]+/environments/(?P<environment>[^/]+)/evaluate$")


def _error(status: int, message: str, error_code: str) -> httpx.Response:
    """An API error answer.

    Args:
        status: The HTTP status.
        message: The message.
        error_code: The machine-readable code.

    Returns:
        The answer.
    """
    body = {"success": False, "status": status, "message": message, "error_code": error_code, "request_id": "req-1"}
    return httpx.Response(status, json=body)


def boolean_flag(key: str = "checkout", *, version: int = 1, archived: bool = False) -> Json:
    """A boolean flag as the API returns it.

    Args:
        key: The flag's key.
        version: Its version.
        archived: Whether it is archived.

    Returns:
        The flag.
    """
    return {
        "key": key,
        "name": key.title(),
        "description": "",
        "kind": "boolean",
        "variations": [{"value": True, "name": "on"}, {"value": False, "name": "off"}],
        "defaults": {"on_variation": 0, "off_variation": 1},
        "client_side": False,
        "tags": [],
        "archived": archived,
        "version": version,
    }


@dataclass
class FakeFlagvane:
    """The fake API's state and the requests it has seen.

    Attributes:
        memberships: What ``GET /me/orgs`` answers.
        flags: The flags by key.
        configs: Each flag's configuration by ``(flag, environment)``.
        conflicts: How many writes still answer with a version conflict.
        requests: Every request seen, in order.
    """

    memberships: list[Json] = field(
        default_factory=lambda: [{"org_id": ORG_ID, "slug": ORG_SLUG, "name": "Acme", "role": "owner"}]
    )
    flags: dict[str, Json] = field(default_factory=lambda: {"checkout": boolean_flag()})
    configs: dict[tuple[str, str], Json] = field(default_factory=dict)
    conflicts: int = 0
    requests: list[httpx.Request] = field(default_factory=list)

    def api(self) -> FlagvaneApi:
        """A client bound to this fake.

        Returns:
            The client.
        """
        return FlagvaneApi(BASE_URL, lambda: BEARER, http=httpx.Client(transport=httpx.MockTransport(self.handle)))

    def config(self, flag: str, environment: str) -> Json:
        """A flag's configuration in an environment, version 0 when never saved.

        Args:
            flag: The flag's key.
            environment: The environment's key.

        Returns:
            The configuration.
        """
        default: Json = {
            "project_key": "web",
            "environment_key": environment,
            "flag_key": flag,
            "on": False,
            "targeting": {"fallthrough": {"variation": 0}, "targets": [], "rules": [], "prerequisites": []},
            "version": 0,
            "updated_at": None,
        }
        return self.configs.get((flag, environment), default)

    def writes(self) -> list[httpx.Request]:
        """The requests that changed something.

        Returns:
            Every non-GET request.
        """
        return [request for request in self.requests if request.method != "GET"]

    def handle(self, request: httpx.Request) -> httpx.Response:
        """Answer one request.

        Args:
            request: The request.

        Returns:
            The answer.
        """
        self.requests.append(request)
        if request.headers.get("Authorization") != f"Bearer {BEARER}":
            return _error(401, "Not authenticated.", "unauthorized")
        path = request.url.path
        body: JsonValue = json.loads(request.content) if request.content else None
        if path == "/me/orgs":
            return httpx.Response(200, json=self.memberships)
        if request.method != "GET" and self.conflicts > 0:
            self.conflicts -= 1
            return _error(409, "The resource changed since you read it.", "version_conflict")
        return self._route(request, body)

    def _route(self, request: httpx.Request, body: JsonValue) -> httpx.Response:
        """Answer an authenticated management request by its path.

        Args:
            request: The request.
            body: The decoded body.

        Returns:
            The answer.
        """
        path = request.url.path
        if match := _FLAG_ENVIRONMENT_PATH.match(path):
            return self._flag_environment(request.method, match["flag"], match["environment"], body)
        if match := _FLAG_ACTION_PATH.match(path):
            return self._flag_action(match["flag"], match["action"])
        if match := _EVALUATE_PATH.match(path):
            return self._evaluate(match["environment"], body)
        if _LIST_PATH.match(path):
            item: Json = {"key": "web" if path.endswith("projects") else "production", "name": "Web"}
            return httpx.Response(200, json={"items": [{**item, "archived": False, "version": 1}], "cursor": None})
        if match := _FLAG_PATH.match(path):
            return self._flag(request, match["flag"], body)
        return _error(404, "Not found.", "not_found")

    def _flag(self, request: httpx.Request, key: str | None, body: JsonValue) -> httpx.Response:
        """Answer a flag collection or flag request.

        Args:
            request: The request.
            key: The flag's key, or ``None`` for the collection.
            body: The decoded body.

        Returns:
            The answer.
        """
        if key is None and request.method == "GET":
            include = request.url.params.get("include_archived") == "true"
            items = [flag for flag in self.flags.values() if include or flag["archived"] is not True]
            return httpx.Response(200, json={"items": items, "cursor": None})
        if key is None and isinstance(body, dict):
            new_key = str(body["key"])
            if new_key in self.flags:
                return _error(409, f"Flag {new_key!r} already exists.", "already_exists")
            created: Json = {**body, "archived": False, "version": 1}
            self.flags[new_key] = created
            return httpx.Response(201, json=created)
        flag = self.flags.get(key or "")
        if flag is None:
            return _error(404, f"Flag {key!r} was not found.", "not_found")
        if request.method == "PATCH" and isinstance(body, dict):
            version = flag["version"]
            updated: Json = {**flag, **body, "version": version + 1 if isinstance(version, int) else 1}
            self.flags[str(key)] = updated
            return httpx.Response(200, json=updated)
        return httpx.Response(200, json=flag)

    def _flag_action(self, key: str, action: str) -> httpx.Response:
        """Archive or restore a flag.

        Args:
            key: The flag's key.
            action: ``archive`` or ``restore``.

        Returns:
            The answer.
        """
        flag = self.flags.get(key)
        if flag is None:
            return _error(404, f"Flag {key!r} was not found.", "not_found")
        version = flag["version"]
        changed: Json = {
            **flag,
            "archived": action == "archive",
            "version": version + 1 if isinstance(version, int) else 1,
        }
        self.flags[key] = changed
        return httpx.Response(200, json=changed)

    def _flag_environment(self, method: str, flag: str, environment: str, body: JsonValue) -> httpx.Response:
        """Read or replace a flag's configuration in an environment.

        Args:
            method: The HTTP method.
            flag: The flag's key.
            environment: The environment's key.
            body: The decoded body.

        Returns:
            The answer.
        """
        if flag not in self.flags:
            return _error(404, f"Flag {flag!r} was not found.", "not_found")
        current = self.config(flag, environment)
        if method == "GET" or not isinstance(body, dict):
            return httpx.Response(200, json=current)
        if body["version"] != current["version"]:
            return _error(409, "The resource changed since you read it.", "version_conflict")
        version = current["version"]
        saved: Json = {
            **current,
            "on": body["on"],
            "targeting": body["targeting"],
            "version": version + 1 if isinstance(version, int) else 1,
        }
        self.configs[flag, environment] = saved
        return httpx.Response(200, json=saved)

    def _evaluate(self, environment: str, body: JsonValue) -> httpx.Response:
        """Evaluate a flag the simple way: on serves variation 0, off serves variation 1.

        Args:
            environment: The environment's key.
            body: The decoded body.

        Returns:
            The answer.
        """
        if not isinstance(body, dict) or str(body["flag_key"]) not in self.flags:
            return _error(404, "Flag was not found.", "not_found")
        flag = str(body["flag_key"])
        config = self.config(flag, environment)
        index = 0 if config["on"] is True else 1
        return httpx.Response(
            200,
            json={
                "flag_key": flag,
                "value": index == 0,
                "variation_index": index,
                "reason": "STATIC" if index == 0 else "OFF",
                "rule_id": None,
                "error_code": None,
                "prerequisite_key": None,
                "flag_version": config["version"],
            },
        )
