"""An SDK key reads its own org's environment and nothing else, on every route that takes one.

The shared isolation kit walks routes whose path names the org, so it cannot aim the SDK routes,
which take the tenant from the key alone. Two orgs here hold the same project, environment and
flag keys, each serving values that name its own org, so a key resolved against the wrong
tenant, project or environment shows up as a foreign value. The route inventory test fails when a
new route authenticates with an SDK key until it is added to `SDK_KEY_REQUESTS`.
"""

import json
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from http import HTTPStatus
from typing import Final, Literal

import pytest
from fastapi import FastAPI
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute, iter_route_contexts
from fastapi.testclient import TestClient
from httpx2 import Response
from webbpulse.tenancy.core import OrgId
from webbpulse.tenancy.store import OrgScopedRepository

from app.config import get_settings
from app.main import create_app
from app.publisher import SNAPSHOT_PREFIX, SnapshotPublisher
from app.sdk_routes import SNAPSHOT_URL_HEADER, sdk_caller
from app.store import FlagStore
from tests.conftest import OWNER, Tenancy
from tests.test_config_snapshots import RecordingWriter

type KeyKind = Literal["server", "client"]

CDN: Final = "https://d111111abcdef8.cloudfront.net"
PROJECT: Final = "web"
OTHER_PROJECT: Final = "api"
ENVIRONMENTS: Final = ("production", "staging")
SHARED_FLAG: Final = "checkout"
CLIENT_FLAG: Final = "banner"
SECOND_OWNER: Final = "user-second-owner"
KINDS: Final[tuple[KeyKind, KeyKind]] = ("server", "client")
CONTEXT: Final = {"targetingKey": "u-1"}

SDK_KEY_REQUESTS: Final[dict[tuple[str, str], dict[str, object] | None]] = {
    ("GET", "/v1/config"): None,
    ("POST", "/v1/evaluate"): {"flag_key": SHARED_FLAG, "context": CONTEXT},
}
"""Every route that authenticates with an SDK key, with the JSON body each probe sends to it."""


@dataclass(slots=True)
class Org:
    """One seeded org: colliding keys, values naming the org, and its SDK keys.

    Attributes:
        slug: The org's slug, which every value it serves contains.
        org_id: The org's id.
        owner: A client authenticated as the org's owner.
        keys: The secrets of its SDK keys by project, environment and kind.
    """

    slug: str
    org_id: OrgId
    owner: TestClient
    keys: dict[tuple[str, str, KeyKind], str] = field(default_factory=dict[tuple[str, str, KeyKind], str])

    @property
    def only_flag(self) -> str:
        """The flag key that exists in this org alone."""
        return f"{self.slug}-only"

    @property
    def hidden_flag(self) -> str:
        """The flag key that exists only in this org's second project."""
        return f"{self.slug}-api-secret"

    def value(self, flag_key: str, role: str) -> str:
        """The value one of this org's flags serves for a role.

        Args:
            flag_key: The flag.
            role: ``on``, ``off`` or ``staging``.

        Returns:
            A value naming the org, the flag and the role.
        """
        return f"{self.slug}:{flag_key}:{role}"

    def markers(self) -> set[str]:
        """Every string that would only appear in a response carrying this org's data.

        Returns:
            The org id, its key secrets, the slug-bearing values and the flags only it holds.
        """
        return {self.org_id, self.slug, *self.keys.values()}

    def key(self, kind: KeyKind, environment: str = "production", project: str = PROJECT) -> str:
        """One of the org's SDK key secrets.

        Args:
            kind: The key kind.
            environment: The environment it reads.
            project: The project it reads.

        Returns:
            The secret.
        """
        return self.keys[project, environment, kind]


def _created(response: Response) -> Response:
    """Fail unless a seeding request created its resource.

    Args:
        response: The response.

    Returns:
        The response.
    """
    assert response.status_code == HTTPStatus.CREATED, response.text
    return response


def _create_flag(org: Org, project: str, flag_key: str, *, client_side: bool) -> None:
    """Create a string flag serving org-named values, on in production and serving `staging` in staging.

    Args:
        org: The org.
        project: The project.
        flag_key: The flag key.
        client_side: Whether client keys may read it.
    """
    path = f"/v1/orgs/{org.org_id}/projects/{project}"
    body = {
        "key": flag_key,
        "name": f"{org.slug} {flag_key}",
        "kind": "string",
        "client_side": client_side,
        "variations": [{"value": org.value(flag_key, role)} for role in ("on", "off", "staging")],
        "defaults": {"on_variation": 0, "off_variation": 1},
    }
    _created(org.owner.post(f"{path}/flags", json=body))
    for environment, served in (("production", 0), ("staging", 2)):
        configuration = f"{path}/flags/{flag_key}/environments/{environment}"
        version = org.owner.get(configuration).json()["version"]
        targeting = {"off_variation": 1, "fallthrough": {"variation": served}}
        saved = org.owner.put(configuration, json={"version": version, "on": True, "targeting": targeting})
        assert saved.status_code == HTTPStatus.OK, saved.text


def _seed(org: Org) -> Org:
    """Create both projects, both environments, the flags and a key of each kind in each environment.

    Args:
        org: The org, with no resources yet.

    Returns:
        The org, with its keys filled in.
    """
    base = f"/v1/orgs/{org.org_id}/projects"
    flags = {
        PROJECT: [(SHARED_FLAG, False), (CLIENT_FLAG, True), (org.only_flag, True)],
        OTHER_PROJECT: [(org.hidden_flag, True)],
    }
    for project, project_flags in flags.items():
        _created(org.owner.post(base, json={"key": project, "name": project}))
        for environment in ENVIRONMENTS:
            _created(org.owner.post(f"{base}/{project}/environments", json={"key": environment, "name": environment}))
        for flag_key, client_side in project_flags:
            _create_flag(org, project, flag_key, client_side=client_side)
        for environment in ENVIRONMENTS:
            for kind in KINDS:
                minted = org.owner.post(
                    f"{base}/{project}/environments/{environment}/sdk-keys", json={"kind": kind, "name": kind}
                )
                org.keys[project, environment, kind] = _created(minted).json()["secret"]
    return org


@pytest.fixture
def writer() -> RecordingWriter:
    """The in-memory bucket the application publishes snapshots to.

    Returns:
        The writer.
    """
    return RecordingWriter()


@pytest.fixture
def application(tenancy: Tenancy, writer: RecordingWriter, monkeypatch: pytest.MonkeyPatch) -> Iterator[FastAPI]:
    """The application, publishing snapshots to the in-memory bucket behind a CDN.

    Args:
        tenancy: The test tables and stores.
        writer: The in-memory bucket.
        monkeypatch: Sets the CDN URL.

    Yields:
        The application.
    """
    monkeypatch.setenv("SNAPSHOT_CDN_URL", CDN)
    get_settings.cache_clear()
    store = FlagStore(OrgScopedRepository(tenancy.flags), publisher=SnapshotPublisher(writer))
    yield create_app(store=store, directory=tenancy.directory, sdk_keys=tenancy.sdk_keys)
    get_settings.cache_clear()


@pytest.fixture
def orgs(tenancy: Tenancy, client_for: Callable[[str], TestClient]) -> tuple[Org, Org]:
    """Two orgs with different owners, holding the same project, environment and flag keys.

    Args:
        tenancy: The test tables and stores.
        client_for: Builds clients authenticated as one user.

    Returns:
        The two seeded orgs.
    """
    acme = Org("acme", tenancy.create_org("acme"), client_for(OWNER))
    globex = Org("globex", tenancy.create_org("globex", owner=SECOND_OWNER), client_for(SECOND_OWNER))
    return _seed(acme), _seed(globex)


@pytest.fixture
def sdk(application: FastAPI) -> Iterator[TestClient]:
    """A client carrying no user session, as an SDK calls the API.

    Args:
        application: The application under test.

    Yields:
        The client.
    """
    with TestClient(application) as client:
        yield client


def _bearer(secret: str) -> dict[str, str]:
    """Headers presenting an SDK key.

    Args:
        secret: The key.

    Returns:
        The headers.
    """
    return {"Authorization": f"Bearer {secret}"}


def _pairs(orgs: tuple[Org, Org]) -> list[tuple[Org, Org]]:
    """Each org paired with the other, as reader and target.

    Args:
        orgs: The two orgs.

    Returns:
        Both orderings.
    """
    first, second = orgs
    return [(first, second), (second, first)]


def _leaks(response: Response, foreign: Org) -> list[str]:
    """The foreign org's markers found anywhere in a response's body or headers.

    Args:
        response: The response.
        foreign: The org whose data must not appear.

    Returns:
        The markers found, empty when nothing leaked.
    """
    seen = response.text + json.dumps(dict(response.headers))
    return sorted(marker for marker in foreign.markers() if marker in seen)


def _depends_on(dependant: Dependant, target: Callable[..., object]) -> bool:
    """Whether a route's dependency tree calls a dependency anywhere in it.

    Args:
        dependant: The route's or a sub-dependency's dependant.
        target: The dependency.

    Returns:
        True when the target is called at any depth.
    """
    return dependant.call is target or any(_depends_on(sub, target) for sub in dependant.dependencies)


def test_every_sdk_key_route_is_probed(application: FastAPI) -> None:
    """A route added later that authenticates with an SDK key fails here until it has a probe.

    Args:
        application: The application under test.
    """
    sdk_routes = {
        (method, context.path)
        for context in iter_route_contexts(application.routes)
        if isinstance(context.route, APIRoute) and _depends_on(context.route.dependant, sdk_caller)
        for method in context.methods or ()
    }

    assert sdk_routes == SDK_KEY_REQUESTS.keys()


@pytest.mark.parametrize("route", sorted(SDK_KEY_REQUESTS))
@pytest.mark.parametrize("kind", KINDS)
def test_no_sdk_key_route_answers_with_another_orgs_data(
    orgs: tuple[Org, Org], sdk: TestClient, route: tuple[str, str], kind: KeyKind
) -> None:
    """Every SDK-key route, called with either kind of one org's key, carries none of the other org's data.

    Args:
        orgs: The two seeded orgs.
        sdk: A client with no user session.
        route: The method and path.
        kind: The key kind.
    """
    method, path = route
    for reader, foreign in _pairs(orgs):
        response = sdk.request(method, path, headers=_bearer(reader.key(kind)), json=SDK_KEY_REQUESTS[route])

        assert response.status_code < HTTPStatus.INTERNAL_SERVER_ERROR, response.text
        assert _leaks(response, foreign) == []


@pytest.mark.parametrize("kind", KINDS)
def test_config_serves_only_the_keys_own_environment(orgs: tuple[Org, Org], sdk: TestClient, kind: KeyKind) -> None:
    """The snapshot names the key's own project and environment and holds only its org's flags.

    Args:
        orgs: The two seeded orgs.
        sdk: A client with no user session.
        kind: The key kind.
    """
    for reader, foreign in _pairs(orgs):
        for environment in ENVIRONMENTS:
            response = sdk.get("/v1/config", headers=_bearer(reader.key(kind, environment)))
            snapshot = response.json()

            expected = {CLIENT_FLAG, reader.only_flag} | ({SHARED_FLAG} if kind == "server" else set())
            assert response.status_code == HTTPStatus.OK, response.text
            assert (snapshot["project"], snapshot["environment"]) == (PROJECT, environment)
            assert set(snapshot["flags"]) == expected
            assert reader.value(CLIENT_FLAG, "on") in response.text
            assert foreign.only_flag not in response.text
            assert reader.hidden_flag not in response.text
            assert _leaks(response, foreign) == []


@pytest.mark.parametrize("kind", KINDS)
def test_the_cdn_snapshot_url_points_only_at_the_keys_own_snapshot(
    orgs: tuple[Org, Org], sdk: TestClient, writer: RecordingWriter, kind: KeyKind
) -> None:
    """The CDN path a key is given lies under its own org, project, environment and variant.

    The object there is the snapshot the API served, and it holds nothing of the other org.

    Args:
        orgs: The two seeded orgs.
        sdk: A client with no user session.
        writer: The in-memory bucket.
        kind: The key kind.
    """
    for reader, foreign in _pairs(orgs):
        for environment in ENVIRONMENTS:
            response = sdk.get("/v1/config", headers=_bearer(reader.key(kind, environment)))
            url = response.headers[SNAPSHOT_URL_HEADER]
            key = url.removeprefix(f"{CDN}/")

            assert url.startswith(f"{CDN}/")
            assert key.startswith(f"{SNAPSHOT_PREFIX}/{reader.org_id}/{PROJECT}/{environment}/{kind}/")
            assert foreign.org_id not in url
            assert writer.objects[key] == response.content
            assert _leaks(response, foreign) == []


def test_every_published_snapshot_holds_only_its_own_orgs_data(
    orgs: tuple[Org, Org], sdk: TestClient, writer: RecordingWriter
) -> None:
    """Each object in the bucket lies under one org's prefix and carries none of the other org's values.

    Args:
        orgs: The two seeded orgs.
        sdk: A client with no user session.
        writer: The in-memory bucket.
    """
    for org in orgs:
        for kind in KINDS:
            assert sdk.get("/v1/config", headers=_bearer(org.key(kind))).status_code == HTTPStatus.OK

    for reader, foreign in _pairs(orgs):
        owned = {
            key: body for key, body in writer.objects.items() if key.startswith(f"{SNAPSHOT_PREFIX}/{reader.org_id}/")
        }
        assert owned
        assert [key for key, body in owned.items() if foreign.slug in body.decode()] == []
    assert all(any(key.startswith(f"{SNAPSHOT_PREFIX}/{org.org_id}/") for org in orgs) for key in writer.objects)


def test_evaluation_of_a_colliding_flag_key_serves_the_keys_own_org(orgs: tuple[Org, Org], sdk: TestClient) -> None:
    """A flag key both orgs hold evaluates to the key's own org's value, per environment.

    Args:
        orgs: The two seeded orgs.
        sdk: A client with no user session.
    """
    for reader, foreign in _pairs(orgs):
        for environment, role in (("production", "on"), ("staging", "staging")):
            response = sdk.post(
                "/v1/evaluate",
                headers=_bearer(reader.key("server", environment)),
                json={"flag_key": SHARED_FLAG, "context": CONTEXT},
            )

            assert response.status_code == HTTPStatus.OK, response.text
            assert response.json()["value"] == reader.value(SHARED_FLAG, role)
            assert _leaks(response, foreign) == []


def test_evaluation_of_another_orgs_flag_is_not_found(orgs: tuple[Org, Org], sdk: TestClient) -> None:
    """Naming a flag only the other org holds answers 404 and reveals nothing of it.

    Args:
        orgs: The two seeded orgs.
        sdk: A client with no user session.
    """
    for reader, foreign in _pairs(orgs):
        response = sdk.post(
            "/v1/evaluate",
            headers=_bearer(reader.key("server")),
            json={"flag_key": foreign.only_flag, "context": CONTEXT},
        )

        assert response.status_code == HTTPStatus.NOT_FOUND, response.text
        assert foreign.value(foreign.only_flag, "on") not in response.text
        assert foreign.org_id not in response.text


def test_a_key_cannot_evaluate_another_projects_flag(orgs: tuple[Org, Org], sdk: TestClient) -> None:
    """A key for one project answers 404 for a flag of another project in the same org.

    Args:
        orgs: The two seeded orgs.
        sdk: A client with no user session.
    """
    for org in orgs:
        response = sdk.post(
            "/v1/evaluate", headers=_bearer(org.key("server")), json={"flag_key": org.hidden_flag, "context": CONTEXT}
        )
        other_project = sdk.post(
            "/v1/evaluate",
            headers=_bearer(org.key("server", project=OTHER_PROJECT)),
            json={"flag_key": SHARED_FLAG, "context": CONTEXT},
        )

        assert response.status_code == HTTPStatus.NOT_FOUND, response.text
        assert org.value(org.hidden_flag, "on") not in response.text
        assert other_project.status_code == HTTPStatus.NOT_FOUND, other_project.text


@pytest.mark.parametrize(
    "redirect",
    [
        {"org_id": "other"},
        {"project_key": OTHER_PROJECT},
        {"environment_key": "staging"},
    ],
)
def test_an_evaluation_body_cannot_name_another_tenant(
    orgs: tuple[Org, Org], sdk: TestClient, redirect: dict[str, str]
) -> None:
    """A body that tries to choose the org, project or environment is refused, not followed.

    Args:
        orgs: The two seeded orgs.
        sdk: A client with no user session.
        redirect: The field that would move the evaluation elsewhere.
    """
    reader, foreign = orgs
    body = {"flag_key": SHARED_FLAG, "context": CONTEXT, **redirect}
    if "org_id" in redirect:
        body["org_id"] = foreign.org_id

    response = sdk.post("/v1/evaluate", headers=_bearer(reader.key("server")), json=body)

    assert response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY, response.text
    assert _leaks(response, foreign) == []


def test_a_client_key_cannot_evaluate_server_side(orgs: tuple[Org, Org], sdk: TestClient) -> None:
    """A client key is refused by server-side evaluation, whichever org's flag it names.

    Args:
        orgs: The two seeded orgs.
        sdk: A client with no user session.
    """
    for reader, foreign in _pairs(orgs):
        for flag_key in (SHARED_FLAG, foreign.only_flag):
            response = sdk.post(
                "/v1/evaluate", headers=_bearer(reader.key("client")), json={"flag_key": flag_key, "context": CONTEXT}
            )

            assert response.status_code == HTTPStatus.FORBIDDEN, response.text
            assert _leaks(response, foreign) == []


def test_an_sdk_key_is_no_credential_for_the_management_api(
    orgs: tuple[Org, Org], tenancy: Tenancy, writer: RecordingWriter
) -> None:
    """An SDK key sent to another org's, or its own org's, management routes is unauthenticated.

    Args:
        orgs: The two seeded orgs.
        tenancy: The test tables and stores.
        writer: The in-memory bucket.
    """
    store = FlagStore(OrgScopedRepository(tenancy.flags), publisher=SnapshotPublisher(writer))
    unauthenticated = create_app(store=store, directory=tenancy.directory, sdk_keys=tenancy.sdk_keys)
    with TestClient(unauthenticated) as client:
        for reader, foreign in _pairs(orgs):
            for target in (foreign, reader):
                for kind in KINDS:
                    response = client.get(
                        f"/v1/orgs/{target.org_id}/projects/{PROJECT}/flags", headers=_bearer(reader.key(kind))
                    )

                    assert response.status_code == HTTPStatus.UNAUTHORIZED, response.text
                    assert target.value(SHARED_FLAG, "on") not in response.text
