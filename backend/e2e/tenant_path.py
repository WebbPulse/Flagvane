"""The tenant data path the e2e suite walks: a flag read back through the console and the SDK routes.

Every step reads or writes a tenant table: the org directory, the flags table and the SDK keys
table. A broken table name, such as the doubled prefix that broke every tenant path for two
weeks, fails one of them, so the run that introduces it goes red instead of a customer finding it.

Staging writes the whole path itself through `seed_tenant_path` and deletes it afterwards.
Production never writes: it reads the durable synthetic org named by the `PRODUCTION_*`
constants, seeded once outside the suite, through the read-only signed-in session and a client
SDK key from `SDK_KEY_VARIABLE`.
"""

import json
import secrets
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from http import HTTPStatus
from typing import Final, Protocol

from webbpulse.e2e.isolation import JsonValue, ProbeResponse, Requester

from e2e.isolation_cases import SeedingError, seed_org

PRODUCTION_ORG_SLUG: Final = "flagvane-e2e-synthetic"
"""The slug of the durable production org that holds only synthetic e2e data."""

PRODUCTION_PROJECT_KEY: Final = "e2e"
"""The synthetic org's project."""

PRODUCTION_ENVIRONMENT_KEY: Final = "production"
"""The synthetic project's environment the client SDK key reads."""

PRODUCTION_FLAG_KEY: Final = "e2e-tenant-path"
"""The synthetic boolean flag, marked client-side and switched on to serve `True`."""

SDK_KEY_VARIABLE: Final = "FLAGVANE_E2E_SDK_KEY"
"""The variable carrying the synthetic environment's client SDK key on a production run."""

CONFIG_PATH: Final = "/v1/config"
EVALUATE_PATH: Final = "/v1/evaluate"
ORG_LIST_PATH: Final = "/me/orgs"

READ_ATTEMPTS: Final = 5
"""How many times a read that may trail a write is sent before its answer counts."""

READ_RETRY_SECONDS: Final = 1.0
"""How long to wait between those attempts."""


class TenantPathError(SeedingError):
    """A step of the tenant path answered other than a healthy deployment does."""


class SdkRequester(Protocol):
    """Sends requests with explicit headers; `TestClient`, `httpx.Client` and `E2EClient` satisfy it."""

    def request(
        self, method: str, url: str, /, *, json: JsonValue = None, headers: Mapping[str, str] | None = None
    ) -> ProbeResponse:
        """Send one request.

        Args:
            method: The HTTP method.
            url: The path, relative to the API base.
            json: The JSON body, or `None` for no body.
            headers: Extra request headers.

        Returns:
            The response, whatever its status.
        """
        ...


@dataclass(frozen=True)
class TenantPath:
    """The org, project, environment and flag one run reads back, with the SDK key that reads them.

    Attributes:
        org_id: The org.
        project_key: The project.
        environment_key: The environment the SDK key reads.
        flag_key: The boolean flag, switched on to serve `True`.
        sdk_key: The SDK key's secret; kept out of `repr` so a failing assertion never prints it.
    """

    org_id: str
    project_key: str
    environment_key: str
    flag_key: str
    sdk_key: str = field(repr=False)


def _body(response: ProbeResponse, what: str, expected: HTTPStatus = HTTPStatus.OK) -> JsonValue:
    """Decode a response's JSON body, raising unless it answered the expected status.

    Args:
        response: The response.
        what: The request, for the message.
        expected: The status a healthy deployment answers.

    Returns:
        The decoded body.

    Raises:
        TenantPathError: When the status differs.
    """
    if response.status_code != expected:
        msg = f"{what} answered {response.status_code}, not {expected.value}: {response.text[:300]}"
        raise TenantPathError(msg)
    decoded: JsonValue = json.loads(response.text)
    return decoded


def _object(value: JsonValue, what: str) -> Mapping[str, JsonValue]:
    """Narrow a decoded body to a JSON object.

    Args:
        value: The decoded body.
        what: The request, for the message.

    Returns:
        The object.

    Raises:
        TenantPathError: When the body is not an object.
    """
    if not isinstance(value, dict):
        msg = f"{what} answered {type(value).__name__}, not a JSON object."
        raise TenantPathError(msg)
    return value


def _objects(value: JsonValue, what: str) -> list[Mapping[str, JsonValue]]:
    """Narrow a decoded body to a list of JSON objects.

    Args:
        value: The decoded body.
        what: The request, for the message.

    Returns:
        The objects.

    Raises:
        TenantPathError: When the body is not a list of objects.
    """
    if not isinstance(value, list):
        msg = f"{what} answered {type(value).__name__}, not a JSON list."
        raise TenantPathError(msg)
    return [_object(item, what) for item in value]


def seed_tenant_path(requester: Requester, org_id: str) -> TenantPath:
    """Create a project, environment and boolean flag in an org, switch the flag on and mint a server key.

    Args:
        requester: The org owner's client.
        org_id: The org.

    Returns:
        The created path, with the server key's secret.

    Raises:
        TenantPathError: When any request is refused.
    """
    seeded = seed_org(requester, org_id)
    project_key = seeded.params["project_key"]
    environment_key = seeded.params["environment_key"]
    flag_key = seeded.params["flag_key"]
    project = f"/v1/orgs/{org_id}/projects/{project_key}"
    configuration: dict[str, JsonValue] = {"version": 0, "on": True, "targeting": {"fallthrough": {"variation": 0}}}
    configured = requester.request(
        "PUT", f"{project}/flags/{flag_key}/environments/{environment_key}", json=configuration
    )
    _body(configured, "Switching the flag on")
    minted = requester.request(
        "POST",
        f"{project}/environments/{environment_key}/sdk-keys",
        json={"kind": "server", "name": f"Tenant path {secrets.token_hex(3)}"},
    )
    secret = _object(_body(minted, "Minting the server SDK key", HTTPStatus.CREATED), "Minting the server SDK key")
    key = secret.get("secret")
    if not isinstance(key, str) or not key:
        msg = "Minting the server SDK key answered no secret."
        raise TenantPathError(msg)
    return TenantPath(
        org_id=org_id, project_key=project_key, environment_key=environment_key, flag_key=flag_key, sdk_key=key
    )


def _bearer(sdk_key: str) -> dict[str, str]:
    """The header that presents an SDK key.

    Args:
        sdk_key: The key's secret.

    Returns:
        The `Authorization` header.
    """
    return {"Authorization": f"Bearer {sdk_key}"}


def _retrying[T](attempt: Callable[[], T], *, attempts: int, pause: float) -> T:
    """Run a read until it succeeds or the attempts run out, re-raising the last failure.

    Args:
        attempt: The read; raises `TenantPathError` while the answer is not yet right.
        attempts: How many times to try, at least once.
        pause: Seconds between tries.

    Returns:
        The read's result.
    """
    for _ in range(attempts - 1):
        try:
            return attempt()
        except TenantPathError:
            time.sleep(pause)
    return attempt()


def read_flag_from_config(
    client: SdkRequester,
    sdk_key: str,
    flag_key: str,
    *,
    attempts: int = READ_ATTEMPTS,
    pause: float = READ_RETRY_SECONDS,
) -> Mapping[str, JsonValue]:
    """Read the SDK key's config snapshot and return one flag from it.

    Args:
        client: Any client; the SDK key is the only credential sent.
        sdk_key: The SDK key's secret.
        flag_key: The flag that must be in the snapshot.
        attempts: How many times to read before a missing flag counts.
        pause: Seconds between reads.

    Returns:
        The flag's snapshot entry.

    Raises:
        TenantPathError: When the snapshot is refused or never carries the flag.
    """

    def attempt() -> Mapping[str, JsonValue]:
        """Read the snapshot once.

        Returns:
            The flag's entry.

        Raises:
            TenantPathError: When the snapshot is refused or lacks the flag.
        """
        what = f"GET {CONFIG_PATH}"
        snapshot = _object(_body(client.request("GET", CONFIG_PATH, headers=_bearer(sdk_key)), what), what)
        flags = _object(snapshot.get("flags"), f"{what} flags")
        entry = flags.get(flag_key)
        if entry is None:
            msg = f"{what} answered a snapshot without flag {flag_key!r}; it holds {sorted(flags)[:20]}."
            raise TenantPathError(msg)
        return _object(entry, f"{what} flag {flag_key}")

    return _retrying(attempt, attempts=attempts, pause=pause)


def evaluate_flag(
    client: SdkRequester,
    sdk_key: str,
    flag_key: str,
    *,
    attempts: int = READ_ATTEMPTS,
    pause: float = READ_RETRY_SECONDS,
) -> Mapping[str, JsonValue]:
    """Evaluate a switched-on boolean flag with a server SDK key and require it to serve `True`.

    Args:
        client: Any client; the SDK key is the only credential sent.
        sdk_key: The server SDK key's secret.
        flag_key: The flag.
        attempts: How many times to evaluate before a wrong value counts.
        pause: Seconds between evaluations.

    Returns:
        The evaluation.

    Raises:
        TenantPathError: When the evaluation is refused or never serves `True`.
    """
    body: dict[str, JsonValue] = {"flag_key": flag_key, "context": {"targetingKey": f"e2e-{secrets.token_hex(4)}"}}

    def attempt() -> Mapping[str, JsonValue]:
        """Evaluate once.

        Returns:
            The evaluation.

        Raises:
            TenantPathError: When it is refused or serves anything but `True`.
        """
        what = f"POST {EVALUATE_PATH}"
        response = client.request("POST", EVALUATE_PATH, json=body, headers=_bearer(sdk_key))
        evaluation = _object(_body(response, what), what)
        if evaluation.get("value") is not True:
            msg = (
                f"{what} for {flag_key!r} served {evaluation.get('value')!r} with reason "
                f"{evaluation.get('reason')!r} and error {evaluation.get('error_code')!r}, not True."
            )
            raise TenantPathError(msg)
        return evaluation

    return _retrying(attempt, attempts=attempts, pause=pause)


def find_listed_org(requester: Requester, *, org_id: str | None = None, slug: str | None = None) -> str:
    """Find an org in the signed-in user's org list, by id or by slug.

    Args:
        requester: The signed-in user's client.
        org_id: The org's id, when known.
        slug: The org's slug, when the id is not known.

    Returns:
        The listed org's id.

    Raises:
        TenantPathError: When the list is refused or does not carry the org.
    """
    what = f"GET {ORG_LIST_PATH}"
    orgs = _objects(_body(requester.request("GET", ORG_LIST_PATH), what), what)
    for org in orgs:
        listed_id = org.get("org_id")
        if isinstance(listed_id, str) and (listed_id == org_id or (slug is not None and org.get("slug") == slug)):
            return listed_id
    msg = f"{what} answered {len(orgs)} orgs, none of them {org_id or slug!r}."
    raise TenantPathError(msg)


def require_listed_flag(requester: Requester, org_id: str, project_key: str, flag_key: str) -> None:
    """Require a project's flag list to carry one flag.

    Args:
        requester: A member's client.
        org_id: The org.
        project_key: The project.
        flag_key: The flag.

    Raises:
        TenantPathError: When the list is refused or does not carry the flag.
    """
    path = f"/v1/orgs/{org_id}/projects/{project_key}/flags"
    what = f"GET {path}"
    page = _object(_body(requester.request("GET", path), what), what)
    keys = [item.get("key") for item in _objects(page.get("items"), what)]
    if flag_key not in keys:
        msg = f"{what} answered {len(keys)} flags, none of them {flag_key!r}."
        raise TenantPathError(msg)
