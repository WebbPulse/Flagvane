"""The SDK routes' per-key, per-org and failed-authentication rate limits."""

from collections.abc import Callable, Iterator
from http import HTTPStatus
from typing import Final

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from webbpulse.ratelimit import FAILED_CLOSED_RETRY_SECONDS, Quota, TieredRateLimiter
from webbpulse.tenancy.core import OrgId

from app.config import get_settings
from app.routes import SDK_KEYS_STATE
from app.sdk_keys import SdkKeyKind, SdkKeyService, SdkPrincipal
from app.sdk_rate_limit import NAMESPACE, SDK_RATE_LIMITS_STATE, SdkRateLimits, sdk_tiers
from tests.conftest import OWNER, RATE_LIMITS_TABLE, Tenancy

CONFIG: Final = "/v1/config"
EVALUATE: Final = "/v1/evaluate"
NOW: Final = 1_800_000_000.0
KEY_LIMIT: Final = 3
ORG_LIMIT: Final = 4
FAILURE_LIMIT: Final = 2
FLAG: Final = {
    "key": "checkout",
    "name": "checkout",
    "kind": "boolean",
    "client_side": False,
    "variations": [{"value": True}, {"value": False}],
    "defaults": {"on_variation": 0, "off_variation": 1},
}
EVALUATION: Final = {"flag_key": "checkout", "context": {"targetingKey": "user-1"}}


def _clock() -> float:
    """A clock pinned inside one minute, so no window rolls over mid-test.

    Returns:
        The pinned epoch time.
    """
    return NOW


def _limits(*, enabled: bool = True) -> SdkRateLimits:
    """SDK limits small enough to spend in a test, over the test rate-limits table.

    Args:
        enabled: Whether the limits apply.

    Returns:
        The limits.
    """
    tiers = sdk_tiers(
        config=Quota(per_minute=KEY_LIMIT),
        evaluate=Quota(per_minute=KEY_LIMIT),
        org_evaluate=Quota(per_minute=ORG_LIMIT),
    )
    limiter, failure_limiter = (
        TieredRateLimiter(tiers, namespace=NAMESPACE, logical_name=RATE_LIMITS_TABLE, prefix="", clock=_clock)
        for _ in range(2)
    )
    return SdkRateLimits(
        limiter, failure_limiter, enabled=enabled, failed_auth=Quota(per_minute=FAILURE_LIMIT), clock=_clock
    )


@pytest.fixture
def limited(application: FastAPI) -> FastAPI:
    """The application with test-sized SDK limits.

    Args:
        application: The application under test.

    Returns:
        The application.
    """
    setattr(application.state, SDK_RATE_LIMITS_STATE, _limits())
    return application


@pytest.fixture
def unreachable_table(limited: FastAPI, monkeypatch: pytest.MonkeyPatch) -> None:
    """Give the application its production limits over a rate-limits table that does not exist.

    Args:
        limited: The application under test.
        monkeypatch: Points the settings at the missing table.
    """
    with monkeypatch.context() as patched:
        patched.setenv("ENVIRONMENT", "production")
        patched.setenv("RATE_LIMITS_TABLE", "flagvane-test-missing-rate-limits")
        get_settings.cache_clear()
        limits = SdkRateLimits.from_settings(get_settings())
    get_settings.cache_clear()
    assert limits.enabled
    setattr(limited.state, SDK_RATE_LIMITS_STATE, limits)


@pytest.fixture
def owner(client_for: Callable[[str], TestClient]) -> TestClient:
    """A client authenticated as the org owner.

    Args:
        client_for: Builds authenticated clients.

    Returns:
        The client.
    """
    return client_for(OWNER)


@pytest.fixture
def sdk(limited: FastAPI) -> Iterator[TestClient]:
    """A client carrying no user session, from one address.

    Args:
        limited: The application under test.

    Yields:
        The client.
    """
    with TestClient(limited, client=("198.51.100.7", 50000)) as client:
        yield client


@pytest.fixture
def other_address(limited: FastAPI) -> Iterator[TestClient]:
    """A client carrying no user session, from a second address.

    Args:
        limited: The application under test.

    Yields:
        The client.
    """
    with TestClient(limited, client=("203.0.113.9", 50000)) as client:
        yield client


def _server_key(owner: TestClient, org: OrgId) -> str:
    """Create a project, environment and flag in an org and mint a server SDK key for it.

    Args:
        owner: A client authenticated as the org owner.
        org: The org.

    Returns:
        The key's secret.
    """
    path = f"/v1/orgs/{org}/projects/web"
    assert owner.post(f"/v1/orgs/{org}/projects", json={"key": "web", "name": "Web"}).status_code == HTTPStatus.CREATED
    created = owner.post(f"{path}/environments", json={"key": "production", "name": "production"})
    assert created.status_code == HTTPStatus.CREATED, created.text
    flag = owner.post(f"{path}/flags", json=FLAG)
    assert flag.status_code == HTTPStatus.CREATED, flag.text
    return _mint(owner, org, "server")


def _mint(owner: TestClient, org: OrgId, kind: SdkKeyKind) -> str:
    """Mint another SDK key for the environment `_server_key` created in an org.

    Args:
        owner: A client authenticated as the org owner.
        org: The org.
        kind: Whether to mint a server or a client key.

    Returns:
        The key's secret.
    """
    path = f"/v1/orgs/{org}/projects/web/environments/production/sdk-keys"
    minted = owner.post(path, json={"kind": kind, "name": "Key"})
    assert minted.status_code == HTTPStatus.CREATED, minted.text
    secret: str = minted.json()["secret"]
    return secret


def _bearer(secret: str) -> dict[str, str]:
    """Request headers presenting an SDK key.

    Args:
        secret: The key.

    Returns:
        The headers.
    """
    return {"Authorization": f"Bearer {secret}"}


def test_a_key_over_its_limit_gets_429_while_another_tenants_key_still_gets_200(
    tenancy: Tenancy, owner: TestClient, sdk: TestClient
) -> None:
    """One tenant spending its key's quota leaves another tenant's key on the same route untouched."""
    noisy = _server_key(owner, tenancy.create_org("acme"))
    quiet = _server_key(owner, tenancy.create_org("globex"))

    statuses = [sdk.get(CONFIG, headers=_bearer(noisy)).status_code for _ in range(KEY_LIMIT)]
    refused = sdk.get(CONFIG, headers=_bearer(noisy))
    other = sdk.get(CONFIG, headers=_bearer(quiet))

    assert statuses == [HTTPStatus.OK] * KEY_LIMIT
    assert refused.status_code == HTTPStatus.TOO_MANY_REQUESTS
    assert int(refused.headers["retry-after"]) > 0
    assert refused.headers["x-ratelimit-remaining"] == "0"
    assert refused.json()["error_code"] == "rate_limited"
    assert other.status_code == HTTPStatus.OK


def test_config_reads_and_evaluations_are_counted_separately(
    tenancy: Tenancy, owner: TestClient, sdk: TestClient
) -> None:
    """Spending a key's config quota does not spend its evaluation quota."""
    key = _server_key(owner, tenancy.create_org("acme"))
    for _ in range(KEY_LIMIT):
        sdk.get(CONFIG, headers=_bearer(key))

    assert sdk.get(CONFIG, headers=_bearer(key)).status_code == HTTPStatus.TOO_MANY_REQUESTS
    assert sdk.post(EVALUATE, headers=_bearer(key), json=EVALUATION).status_code == HTTPStatus.OK


def _evaluations(sdk: TestClient, secret: str, count: int) -> list[int]:
    """Evaluate the test flag repeatedly with one key.

    Args:
        sdk: The SDK client.
        secret: The key.
        count: How many evaluations to request.

    Returns:
        The response statuses, in order.
    """
    return [sdk.post(EVALUATE, headers=_bearer(secret), json=EVALUATION).status_code for _ in range(count)]


def test_an_orgs_keys_share_its_evaluation_limit_and_another_org_keeps_its_own(
    tenancy: Tenancy, owner: TestClient, sdk: TestClient
) -> None:
    """Two keys, each under its own limit, are refused together at the org's, and another org is not."""
    acme = tenancy.create_org("acme")
    first = _server_key(owner, acme)
    second = _mint(owner, acme, "server")
    other = _server_key(owner, tenancy.create_org("globex"))
    half = ORG_LIMIT // 2

    allowed = _evaluations(sdk, first, half) + _evaluations(sdk, second, half)
    refused = sdk.post(EVALUATE, headers=_bearer(second), json=EVALUATION)

    assert half < KEY_LIMIT
    assert allowed == [HTTPStatus.OK] * ORG_LIMIT
    assert refused.status_code == HTTPStatus.TOO_MANY_REQUESTS
    assert refused.json()["error_code"] == "rate_limited"
    assert int(refused.headers["retry-after"]) > 0
    assert refused.headers["x-ratelimit-limit"] == str(ORG_LIMIT)
    assert _evaluations(sdk, first, 1) == [HTTPStatus.TOO_MANY_REQUESTS]
    assert _evaluations(sdk, other, 1) == [HTTPStatus.OK]


def test_a_spent_org_evaluation_limit_leaves_config_reads_alone(
    tenancy: Tenancy, owner: TestClient, sdk: TestClient
) -> None:
    """An org at its evaluation limit still reads its config."""
    acme = tenancy.create_org("acme")
    first = _server_key(owner, acme)
    second = _mint(owner, acme, "server")
    _evaluations(sdk, first, KEY_LIMIT)

    assert _evaluations(sdk, second, 2) == [HTTPStatus.OK, HTTPStatus.TOO_MANY_REQUESTS]
    assert sdk.get(CONFIG, headers=_bearer(second)).status_code == HTTPStatus.OK


def test_client_keys_do_not_spend_the_orgs_evaluation_limit(
    tenancy: Tenancy, owner: TestClient, sdk: TestClient
) -> None:
    """Evaluations refused to client keys leave the org's whole limit to its server keys."""
    acme = tenancy.create_org("acme")
    first = _server_key(owner, acme)
    second = _mint(owner, acme, "server")
    clients = [_mint(owner, acme, "client") for _ in range(2)]
    half = ORG_LIMIT // 2

    refused = [code for client in clients for code in _evaluations(sdk, client, KEY_LIMIT)]

    assert refused == [HTTPStatus.FORBIDDEN] * (KEY_LIMIT * 2)
    assert _evaluations(sdk, first, half) + _evaluations(sdk, second, half) == [HTTPStatus.OK] * ORG_LIMIT


def test_repeated_failed_authentication_is_refused_before_any_key_lookup(
    tenancy: Tenancy, owner: TestClient, sdk: TestClient, limited: FastAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An address that spends its failed authentications is refused without its key being looked up."""
    valid = _server_key(owner, tenancy.create_org("acme"))
    keys: SdkKeyService = getattr(limited.state, SDK_KEYS_STATE)
    lookups: list[str] = []
    resolve = keys.resolve

    async def counting_resolve(secret: str) -> SdkPrincipal | None:
        """Record each key lookup, then look the key up.

        Args:
            secret: The presented key.

        Returns:
            What the real lookup answers.
        """
        lookups.append(secret)
        return await resolve(secret)

    monkeypatch.setattr(keys, "resolve", counting_resolve)

    failures = [sdk.get(CONFIG, headers=_bearer(f"junk-{n}")).status_code for n in range(FAILURE_LIMIT)]
    spent = sdk.get(CONFIG, headers=_bearer("junk-last"))
    lookups_when_spent = len(lookups)
    blocked = sdk.get(CONFIG, headers=_bearer(valid))
    missing = sdk.get(CONFIG)

    assert failures == [HTTPStatus.UNAUTHORIZED] * FAILURE_LIMIT
    assert spent.status_code == HTTPStatus.TOO_MANY_REQUESTS
    assert blocked.status_code == HTTPStatus.TOO_MANY_REQUESTS
    assert int(blocked.headers["retry-after"]) > 0
    assert missing.status_code == HTTPStatus.TOO_MANY_REQUESTS
    assert len(lookups) == lookups_when_spent


def test_a_blocked_address_does_not_block_another_address(
    tenancy: Tenancy, owner: TestClient, sdk: TestClient, other_address: TestClient
) -> None:
    """Failed authentications are counted per client address."""
    valid = _server_key(owner, tenancy.create_org("acme"))
    for n in range(FAILURE_LIMIT + 1):
        sdk.get(CONFIG, headers=_bearer(f"junk-{n}"))

    assert sdk.get(CONFIG, headers=_bearer(valid)).status_code == HTTPStatus.TOO_MANY_REQUESTS
    assert other_address.get(CONFIG, headers=_bearer(valid)).status_code == HTTPStatus.OK


def test_disabled_limits_allow_every_request(
    tenancy: Tenancy, owner: TestClient, sdk: TestClient, limited: FastAPI
) -> None:
    """With rate limiting off, neither a busy key nor repeated failures are refused."""
    setattr(limited.state, SDK_RATE_LIMITS_STATE, _limits(enabled=False))
    key = _server_key(owner, tenancy.create_org("acme"))

    keyed = [sdk.get(CONFIG, headers=_bearer(key)).status_code for _ in range(KEY_LIMIT + 1)]
    failed = [sdk.get(CONFIG, headers=_bearer("junk")).status_code for _ in range(FAILURE_LIMIT + 1)]

    assert keyed == [HTTPStatus.OK] * (KEY_LIMIT + 1)
    assert failed == [HTTPStatus.UNAUTHORIZED] * (FAILURE_LIMIT + 1)


@pytest.mark.usefixtures("unreachable_table")
def test_a_limiter_error_serves_key_and_org_checks(tenancy: Tenancy, owner: TestClient, sdk: TestClient) -> None:
    """A verified key keeps reading config and evaluating while nothing can be counted."""
    key = _server_key(owner, tenancy.create_org("acme"))

    assert sdk.get(CONFIG, headers=_bearer(key)).status_code == HTTPStatus.OK
    assert sdk.post(EVALUATE, headers=_bearer(key), json=EVALUATION).status_code == HTTPStatus.OK


@pytest.mark.usefixtures("unreachable_table")
def test_a_limiter_error_refuses_a_failed_authentication_but_not_its_address(
    tenancy: Tenancy, owner: TestClient, sdk: TestClient
) -> None:
    """A bad key that cannot be counted gets a short 429, and a valid key from its address is served."""
    valid = _server_key(owner, tenancy.create_org("acme"))

    refused = sdk.get(CONFIG, headers=_bearer("junk"))
    served = sdk.get(CONFIG, headers=_bearer(valid))

    assert refused.status_code == HTTPStatus.TOO_MANY_REQUESTS
    assert refused.json()["error_code"] == "rate_limited"
    assert 0 < int(refused.headers["retry-after"]) <= FAILED_CLOSED_RETRY_SECONDS
    assert served.status_code == HTTPStatus.OK


@pytest.mark.parametrize(("environment", "enabled"), [("production", True), ("staging", False), ("local", False)])
def test_the_settings_limit_where_the_environment_rate_limits(
    monkeypatch: pytest.MonkeyPatch, environment: str, *, enabled: bool
) -> None:
    """The limits follow the estate convention: production limits, local and staging do not."""
    monkeypatch.setenv("ENVIRONMENT", environment)
    get_settings.cache_clear()
    try:
        limits = SdkRateLimits.from_settings(get_settings())
    finally:
        get_settings.cache_clear()

    assert limits.enabled is enabled
