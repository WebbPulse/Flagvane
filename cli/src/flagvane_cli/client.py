"""A thin typed client over the Flagvane management API under ``/v1/orgs`` and ``/me``.

Every call sends a bearer access token from a token provider, decodes the answer into a model
that keeps any field it does not name, and turns an error answer into an `ApiError` carrying
the API's message and a hint.
"""

from collections.abc import Callable, Mapping
from types import TracebackType
from typing import Final, Self
from urllib.parse import quote

import httpx
from pydantic import BaseModel, ConfigDict, JsonValue, TypeAdapter, ValidationError

from flagvane_cli.errors import FlagvaneError, api_error

DEFAULT_TIMEOUT_SECONDS: Final = 30.0
"""How long one request may take."""

USER_AGENT: Final = "flagvane-cli"
"""The User-Agent every request carries."""

type Json = dict[str, JsonValue]
"""A JSON object."""

type TokenProvider = Callable[[], str]
"""Returns a current bearer access token, refreshing it when needed."""


class _Model(BaseModel):
    """A response model that keeps the fields it does not name, so `--json` shows everything."""

    model_config = ConfigDict(extra="allow")


class OrgMembership(_Model):
    """An org the caller belongs to.

    Attributes:
        org_id: The org's id.
        slug: The org's slug.
        name: The org's name.
        role: The caller's role in it.
    """

    org_id: str
    slug: str
    name: str
    role: str


class Project(_Model):
    """A project.

    Attributes:
        key: The project's key.
        name: Its name.
        archived: Whether it is archived.
        version: Its version.
    """

    key: str
    name: str
    archived: bool
    version: int


class Environment(_Model):
    """An environment of a project.

    Attributes:
        key: The environment's key.
        name: Its name.
        archived: Whether it is archived.
        version: Its version.
    """

    key: str
    name: str
    archived: bool
    version: int


class FlagDefaults(_Model):
    """The variations a flag serves before it is configured in an environment.

    Attributes:
        on_variation: Served while on.
        off_variation: Served while off.
    """

    on_variation: int
    off_variation: int


class Flag(_Model):
    """A flag.

    Attributes:
        key: The flag's key.
        name: Its name.
        kind: The type of value it serves.
        variations: The values it can serve.
        defaults: Its default on and off variations.
        archived: Whether it is archived.
        version: Its version.
    """

    key: str
    name: str
    kind: str
    variations: list[Json]
    defaults: FlagDefaults
    archived: bool
    version: int


class FlagEnvironment(_Model):
    """A flag's configuration in one environment.

    Attributes:
        project_key: The project.
        environment_key: The environment.
        flag_key: The flag.
        on: Whether the flag is on.
        targeting: How it serves while on and what it serves while off.
        version: Its version, 0 until first saved.
    """

    project_key: str
    environment_key: str
    flag_key: str
    on: bool
    targeting: Json
    version: int


class Evaluation(_Model):
    """What a flag serves a context.

    Attributes:
        flag_key: The flag.
        value: The served value.
        variation_index: The served variation, or ``None``.
        reason: Why it was served.
        flag_version: The configuration version evaluated.
    """

    flag_key: str
    value: JsonValue
    variation_index: int | None
    reason: str
    flag_version: int


class Page[T](_Model):
    """One page of a list.

    Attributes:
        items: The page's items.
        cursor: Pass back for the next page; ``None`` on the last.
    """

    items: list[T]
    cursor: str | None


_MEMBERSHIPS: Final = TypeAdapter(list[OrgMembership])
"""Decodes ``GET /me/orgs``."""


def _segment(value: str) -> str:
    """Quote one path segment.

    Args:
        value: The raw segment.

    Returns:
        The segment with every reserved character escaped.
    """
    return quote(value, safe="")


class FlagvaneApi:
    """The management API for one base URL and one caller."""

    def __init__(
        self,
        base_url: str,
        token: TokenProvider,
        *,
        http: httpx.Client | None = None,
    ) -> None:
        """Bind the client to an API and a token provider. Makes no request.

        Args:
            base_url: The API's base URL, such as ``https://api.example.com``.
            token: Returns a current access token.
            http: The HTTP client, defaulting to a new one owned by this client.
        """
        self._base_url = base_url.rstrip("/")
        self._token = token
        self._owns_http = http is None
        self._http = http or httpx.Client(timeout=DEFAULT_TIMEOUT_SECONDS)

    def close(self) -> None:
        """Close the HTTP client when this client created it."""
        if self._owns_http:
            self._http.close()

    def __enter__(self) -> Self:
        """Use the client as a context manager.

        Returns:
            The client.
        """
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """Close the client on leaving the block.

        Args:
            exc_type: The exception type, if one was raised.
            exc: The exception, if one was raised.
            traceback: Its traceback.
        """
        self.close()

    def _request(
        self,
        method: str,
        path: str,
        *,
        json: Json | None = None,
        params: Mapping[str, str | int | bool] | None = None,
    ) -> JsonValue:
        """Send one request and decode its JSON answer.

        Args:
            method: The HTTP method.
            path: The path under the base URL.
            json: The JSON body, if any.
            params: The query parameters, if any.

        Returns:
            The decoded body.

        Raises:
            FlagvaneError: When the API cannot be reached or answers with something not JSON.
            ApiError: When the API answers with an error status.
        """
        headers = {
            "Authorization": f"Bearer {self._token()}",
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
        }
        try:
            response = self._http.request(
                method, f"{self._base_url}{path}", headers=headers, json=json, params=dict(params or {})
            )
        except httpx.HTTPError as exc:
            msg = f"Could not reach {self._base_url}: {type(exc).__name__}."
            raise FlagvaneError(msg, "Check FLAGVANE_API_URL and your network, then try again.") from exc
        body: JsonValue
        try:
            body = response.json()
        except ValueError:
            body = None
        if response.is_error:
            raise api_error(response.status_code, body)
        return body

    def _decode[T](self, adapter: TypeAdapter[T], body: JsonValue) -> T:
        """Decode an answer into its model.

        Args:
            adapter: The model's adapter.
            body: The decoded JSON body.

        Returns:
            The model.

        Raises:
            FlagvaneError: When the answer is not the shape this client expects.
        """
        try:
            return adapter.validate_python(body)
        except ValidationError as exc:
            msg = "The API answered in a shape this CLI does not understand."
            raise FlagvaneError(msg, "Upgrade flagvane-cli to match the API.") from exc

    @staticmethod
    def _org(org_id: str) -> str:
        """The path of one org.

        Args:
            org_id: The org's id.

        Returns:
            The path.
        """
        return f"/v1/orgs/{_segment(org_id)}"

    def _project(self, org_id: str, project: str) -> str:
        """The path of one project.

        Args:
            org_id: The org's id.
            project: The project's key.

        Returns:
            The path.
        """
        return f"{self._org(org_id)}/projects/{_segment(project)}"

    def _flag(self, org_id: str, project: str, flag: str) -> str:
        """The path of one flag.

        Args:
            org_id: The org's id.
            project: The project's key.
            flag: The flag's key.

        Returns:
            The path.
        """
        return f"{self._project(org_id, project)}/flags/{_segment(flag)}"

    def list_orgs(self) -> list[OrgMembership]:
        """The orgs the caller belongs to.

        Returns:
            Each membership.
        """
        return self._decode(_MEMBERSHIPS, self._request("GET", "/me/orgs"))

    def list_projects(self, org_id: str, *, cursor: str | None = None, limit: int = 50) -> Page[Project]:
        """One page of an org's live projects.

        Args:
            org_id: The org's id.
            cursor: The previous page's cursor.
            limit: The page size.

        Returns:
            The page.
        """
        params = _paging(cursor, limit, include_archived=False)
        body = self._request("GET", f"{self._org(org_id)}/projects", params=params)
        return self._decode(TypeAdapter(Page[Project]), body)

    def list_environments(
        self, org_id: str, project: str, *, cursor: str | None = None, limit: int = 50
    ) -> Page[Environment]:
        """One page of a project's live environments.

        Args:
            org_id: The org's id.
            project: The project's key.
            cursor: The previous page's cursor.
            limit: The page size.

        Returns:
            The page.
        """
        params = _paging(cursor, limit, include_archived=False)
        body = self._request("GET", f"{self._project(org_id, project)}/environments", params=params)
        return self._decode(TypeAdapter(Page[Environment]), body)

    def list_flags(
        self,
        org_id: str,
        project: str,
        *,
        cursor: str | None = None,
        limit: int = 50,
        include_archived: bool = False,
    ) -> Page[Flag]:
        """One page of a project's flags.

        Args:
            org_id: The org's id.
            project: The project's key.
            cursor: The previous page's cursor.
            limit: The page size.
            include_archived: Whether archived flags are listed too.

        Returns:
            The page.
        """
        params = _paging(cursor, limit, include_archived=include_archived)
        body = self._request("GET", f"{self._project(org_id, project)}/flags", params=params)
        return self._decode(TypeAdapter(Page[Flag]), body)

    def get_flag(self, org_id: str, project: str, flag: str) -> Flag:
        """Read a flag.

        Args:
            org_id: The org's id.
            project: The project's key.
            flag: The flag's key.

        Returns:
            The flag.
        """
        return self._decode(TypeAdapter(Flag), self._request("GET", self._flag(org_id, project, flag)))

    def create_flag(self, org_id: str, project: str, body: Json) -> Flag:
        """Create a flag.

        Args:
            org_id: The org's id.
            project: The project's key.
            body: The ``FlagCreate`` body.

        Returns:
            The created flag.
        """
        created = self._request("POST", f"{self._project(org_id, project)}/flags", json=body)
        return self._decode(TypeAdapter(Flag), created)

    def update_flag(self, org_id: str, project: str, flag: str, body: Json) -> Flag:
        """Change a flag's name, description, variations, defaults, client-side setting or tags.

        Args:
            org_id: The org's id.
            project: The project's key.
            flag: The flag's key.
            body: The ``FlagUpdate`` body, carrying the version it replaces.

        Returns:
            The updated flag.
        """
        updated = self._request("PATCH", self._flag(org_id, project, flag), json=body)
        return self._decode(TypeAdapter(Flag), updated)

    def archive_flag(self, org_id: str, project: str, flag: str, version: int) -> Flag:
        """Archive a flag.

        Args:
            org_id: The org's id.
            project: The project's key.
            flag: The flag's key.
            version: The version it replaces.

        Returns:
            The archived flag.
        """
        body = self._request("POST", f"{self._flag(org_id, project, flag)}/archive", json={"version": version})
        return self._decode(TypeAdapter(Flag), body)

    def restore_flag(self, org_id: str, project: str, flag: str, version: int) -> Flag:
        """Restore an archived flag.

        Args:
            org_id: The org's id.
            project: The project's key.
            flag: The flag's key.
            version: The version it replaces.

        Returns:
            The restored flag.
        """
        body = self._request("POST", f"{self._flag(org_id, project, flag)}/restore", json={"version": version})
        return self._decode(TypeAdapter(Flag), body)

    def get_flag_environment(self, org_id: str, project: str, flag: str, environment: str) -> FlagEnvironment:
        """Read a flag's configuration in one environment.

        Args:
            org_id: The org's id.
            project: The project's key.
            flag: The flag's key.
            environment: The environment's key.

        Returns:
            The configuration, version 0 when never saved.
        """
        path = f"{self._flag(org_id, project, flag)}/environments/{_segment(environment)}"
        return self._decode(TypeAdapter(FlagEnvironment), self._request("GET", path))

    def put_flag_environment(  # noqa: PLR0913
        self,
        org_id: str,
        project: str,
        flag: str,
        environment: str,
        *,
        version: int,
        on: bool,
        targeting: Json,
    ) -> FlagEnvironment:
        """Replace a flag's configuration in one environment.

        Args:
            org_id: The org's id.
            project: The project's key.
            flag: The flag's key.
            environment: The environment's key.
            version: The version it replaces.
            on: Whether the flag is on.
            targeting: How it serves.

        Returns:
            The configuration as saved.
        """
        path = f"{self._flag(org_id, project, flag)}/environments/{_segment(environment)}"
        body = self._request("PUT", path, json={"version": version, "on": on, "targeting": targeting})
        return self._decode(TypeAdapter(FlagEnvironment), body)

    def evaluate(self, org_id: str, project: str, environment: str, flag: str, context: Json) -> Evaluation:
        """Evaluate a flag for a context in one environment.

        Args:
            org_id: The org's id.
            project: The project's key.
            environment: The environment's key.
            flag: The flag's key.
            context: The evaluation context.

        Returns:
            What the flag serves.
        """
        path = f"{self._project(org_id, project)}/environments/{_segment(environment)}/evaluate"
        body = self._request("POST", path, json={"flag_key": flag, "context": context})
        return self._decode(TypeAdapter(Evaluation), body)


def _paging(cursor: str | None, limit: int, *, include_archived: bool) -> dict[str, str | int | bool]:
    """The query parameters of a list call.

    Args:
        cursor: The previous page's cursor.
        limit: The page size.
        include_archived: Whether archived items are listed too.

    Returns:
        The parameters, leaving out what is unset.
    """
    params: dict[str, str | int | bool] = {"limit": limit}
    if cursor is not None:
        params["cursor"] = cursor
    if include_archived:
        params["include_archived"] = "true"
    return params
