"""Tests for the billing write guard: a lapsed org's management API is read-only while evaluation keeps serving."""

import asyncio
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from typing import Final

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from webbpulse.billing.core import BillingState, SubscriptionStatus
from webbpulse.billing.fastapi import BILLING_LAPSED_ERROR_CODE
from webbpulse.tenancy.core import OrgId, OrgRole, SuspensionCause

from app.billing import PRO_LOOKUP_KEY
from tests.conftest import OUTSIDER, OWNER, Tenancy
from tests.test_api import BOOLEAN_FLAG

PROJECT: Final = "web"
ENVIRONMENT: Final = "production"
FLAG: Final = "new-checkout"
ADMIN: Final = "user-admin"
VIEWER: Final = "user-viewer"
GRACE_EXPIRED: Final = timedelta(days=8)
"""Longer than the catalogue's default seven-day grace period."""


@dataclass(frozen=True)
class OrgBilling:
    """Writes the org's billing state and status, as the webhook and reconcile do.

    Attributes:
        tenancy: The test tables and stores.
        org: The org.
    """

    tenancy: Tenancy
    org: OrgId

    def put(self, status: SubscriptionStatus | None, *, past_due_since: datetime | None = None) -> None:
        """Store the org's billing state.

        Args:
            status: The subscription's Stripe status, or None for no subscription.
            past_due_since: When the subscription went ``past_due``.
        """
        state = BillingState(
            org_id=self.org,
            plan_lookup_key=PRO_LOOKUP_KEY if status is not None else None,
            status=status,
            past_due_since=past_due_since,
        )
        asyncio.run(self.tenancy.directory.put_billing(self.org, state.to_item(), event_created=datetime.now(UTC)))

    def suspend(self, cause: SuspensionCause) -> None:
        """Suspend the org.

        Args:
            cause: Why it is suspended.
        """
        asyncio.run(self.tenancy.directory.set_status(self.org, "suspended", cause=cause))


@pytest.fixture
def org(tenancy: Tenancy) -> OrgId:
    """An org owned by `OWNER`.

    Args:
        tenancy: The test tables and stores.

    Returns:
        The org's id.
    """
    return tenancy.create_org("acme")


@pytest.fixture
def billing(tenancy: Tenancy, org: OrgId) -> OrgBilling:
    """The org's billing writer.

    Args:
        tenancy: The test tables and stores.
        org: The org.

    Returns:
        The writer.
    """
    return OrgBilling(tenancy, org)


@pytest.fixture
def sdk(application: FastAPI) -> Iterator[TestClient]:
    """A client carrying no user claims, as an SDK calls.

    Args:
        application: The application under test.

    Yields:
        The client.
    """
    with TestClient(application) as client:
        yield client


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
def project(owner: TestClient, org: OrgId) -> str:
    """Create a project with an environment and a flag turned on, while the org is entitled.

    Args:
        owner: A client authenticated as the org owner.
        org: The org.

    Returns:
        The project's path.
    """
    base = f"/v1/orgs/{org}"
    path = f"{base}/projects/{PROJECT}"
    assert owner.post(f"{base}/projects", json={"key": PROJECT, "name": "Web"}).status_code == HTTPStatus.CREATED
    created = owner.post(f"{path}/environments", json={"key": ENVIRONMENT, "name": "Production"})
    assert created.status_code == HTTPStatus.CREATED
    assert owner.post(f"{path}/flags", json=BOOLEAN_FLAG).status_code == HTTPStatus.CREATED
    configured = owner.put(
        f"{path}/flags/{FLAG}/environments/{ENVIRONMENT}",
        json={"version": 0, "on": True, "targeting": {"fallthrough": {"variation": 0}}},
    )
    assert configured.status_code == HTTPStatus.OK
    return path


@pytest.fixture
def sdk_key(owner: TestClient, project: str) -> str:
    """Mint a server SDK key for the environment while the org is entitled.

    Args:
        owner: A client authenticated as the org owner.
        project: The project's path.

    Returns:
        The key's secret.
    """
    minted = owner.post(f"{project}/environments/{ENVIRONMENT}/sdk-keys", json={"kind": "server", "name": "Backend"})
    assert minted.status_code == HTTPStatus.CREATED
    secret: str = minted.json()["secret"]
    return secret


@dataclass(frozen=True)
class MintedKey:
    """An SDK key minted while the org was entitled.

    Attributes:
        id: The key's id.
        secret: The key's secret.
        revoke_path: The route revoking it.
    """

    id: str
    secret: str
    revoke_path: str


@pytest.fixture
def minted(owner: TestClient, project: str) -> MintedKey:
    """Mint a server SDK key for the environment while the org is entitled, keeping its id.

    Args:
        owner: A client authenticated as the org owner.
        project: The project's path.

    Returns:
        The key.
    """
    keys = f"{project}/environments/{ENVIRONMENT}/sdk-keys"
    response = owner.post(keys, json={"kind": "server", "name": "Leaked"})
    assert response.status_code == HTTPStatus.CREATED
    body = response.json()
    return MintedKey(id=body["id"], secret=body["secret"], revoke_path=f"{keys}/{body['id']}/revoke")


def _member(
    tenancy: Tenancy, client_for: Callable[[str], TestClient], org: OrgId, user: str, role: OrgRole
) -> TestClient:
    """Add a member to the org and return a client authenticated as them.

    Args:
        tenancy: The test tables and stores.
        client_for: Builds authenticated clients.
        org: The org.
        user: The member's user id.
        role: The member's role.

    Returns:
        The client.
    """
    tenancy.add_member(org, user, role)
    return client_for(user)


def _create_flag(owner: TestClient, project: str, key: str) -> int:
    """Try to create a flag and return the status code.

    Args:
        owner: A client authenticated as the org owner.
        project: The project's path.
        key: The new flag's key.

    Returns:
        The response status code.
    """
    return owner.post(f"{project}/flags", json={**BOOLEAN_FLAG, "key": key}).status_code


def _assert_billing_lapsed(response_json: object) -> None:
    """Assert a response body is the ``billing_lapsed`` refusal.

    Args:
        response_json: The decoded body.
    """
    assert isinstance(response_json, dict)
    assert response_json["error_code"] == BILLING_LAPSED_ERROR_CODE
    assert "lapsed" in response_json["message"]


@pytest.mark.parametrize("status", ["unpaid", "paused"])
def test_a_lapsed_org_cannot_write(
    billing: OrgBilling, owner: TestClient, project: str, status: SubscriptionStatus
) -> None:
    """Every kind of management write to a lapsed org answers 402 ``billing_lapsed``."""
    billing.put(status)

    writes = [
        owner.post(f"/v1/orgs/{billing.org}/projects", json={"key": "api", "name": "API"}),
        owner.patch(project, json={"version": 1, "name": "Renamed"}),
        owner.post(f"{project}/flags", json={**BOOLEAN_FLAG, "key": "other"}),
        owner.put(
            f"{project}/flags/{FLAG}/environments/{ENVIRONMENT}",
            json={"version": 1, "on": False, "targeting": {"fallthrough": {"variation": 0}}},
        ),
        owner.post(f"{project}/flags/{FLAG}/archive"),
        owner.post(f"{project}/environments/{ENVIRONMENT}/sdk-keys", json={"kind": "server", "name": "X"}),
    ]

    for response in writes:
        assert response.status_code == HTTPStatus.PAYMENT_REQUIRED
        _assert_billing_lapsed(response.json())


def test_past_due_beyond_grace_is_lapsed_without_a_webhook(
    billing: OrgBilling, owner: TestClient, project: str
) -> None:
    """``past_due`` past its grace period refuses writes though the org was never suspended."""
    billing.put("past_due", past_due_since=datetime.now(UTC) - GRACE_EXPIRED)

    response = owner.post(f"{project}/flags", json={**BOOLEAN_FLAG, "key": "other"})

    assert response.status_code == HTTPStatus.PAYMENT_REQUIRED
    _assert_billing_lapsed(response.json())


def test_an_org_in_grace_can_write(billing: OrgBilling, owner: TestClient, project: str) -> None:
    """A ``past_due`` org inside its grace period keeps writing."""
    billing.put("past_due", past_due_since=datetime.now(UTC) - timedelta(days=1))

    assert _create_flag(owner, project, "other") == HTTPStatus.CREATED


@pytest.mark.parametrize("status", ["active", "trialing", "canceled", None])
def test_an_entitled_or_free_org_can_write(
    billing: OrgBilling, owner: TestClient, project: str, status: SubscriptionStatus | None
) -> None:
    """A paying org, and one never subscribed or whose subscription ended onto the free plan, writes."""
    billing.put(status)

    assert _create_flag(owner, project, "other") == HTTPStatus.CREATED


def test_an_org_with_no_billing_record_can_write(owner: TestClient, project: str) -> None:
    """An org the webhook never wrote billing for falls back to the free plan."""
    assert _create_flag(owner, project, "other") == HTTPStatus.CREATED


def test_a_lapsed_org_still_reads(billing: OrgBilling, owner: TestClient, project: str) -> None:
    """Reads of a lapsed org's configuration and billing answer as usual."""
    billing.put("unpaid")

    assert owner.get(f"/v1/orgs/{billing.org}/projects").status_code == HTTPStatus.OK
    assert owner.get(f"{project}/flags/{FLAG}/environments/{ENVIRONMENT}").status_code == HTTPStatus.OK
    assert owner.get(f"/v1/orgs/{billing.org}/billing").status_code == HTTPStatus.OK


def test_a_lapsed_org_keeps_evaluating(
    billing: OrgBilling, owner: TestClient, project: str, sdk_key: str, sdk: TestClient
) -> None:
    """The SDK snapshot, SDK evaluation and the member evaluate route serve the last configuration."""
    billing.put("unpaid")
    bearer = {"Authorization": f"Bearer {sdk_key}"}
    request = {"flag_key": FLAG, "context": {"targetingKey": "user-1"}}

    snapshot = sdk.get("/v1/config", headers=bearer)
    evaluated = sdk.post("/v1/evaluate", json=request, headers=bearer)
    member = owner.post(f"{project}/environments/{ENVIRONMENT}/evaluate", json=request)

    assert snapshot.status_code == HTTPStatus.OK
    assert evaluated.status_code == HTTPStatus.OK
    assert evaluated.json()["value"] is True
    assert member.status_code == HTTPStatus.OK
    assert member.json()["value"] is True


def test_a_billing_suspended_org_gets_the_billing_error(
    billing: OrgBilling, owner: TestClient, project: str, sdk_key: str, sdk: TestClient
) -> None:
    """An org the webhook suspended for lapsing is refused with ``billing_lapsed`` and still evaluates."""
    billing.put("unpaid")
    billing.suspend("billing")

    response = owner.post(f"{project}/flags", json={**BOOLEAN_FLAG, "key": "other"})
    evaluated = sdk.post(
        "/v1/evaluate",
        json={"flag_key": FLAG, "context": {"targetingKey": "user-1"}},
        headers={"Authorization": f"Bearer {sdk_key}"},
    )

    assert response.status_code == HTTPStatus.PAYMENT_REQUIRED
    _assert_billing_lapsed(response.json())
    assert evaluated.status_code == HTTPStatus.OK


def test_a_billing_suspension_answers_billing_lapsed_whatever_the_entitlement(
    billing: OrgBilling, owner: TestClient, project: str
) -> None:
    """A billing suspension answers 402 ``billing_lapsed``, not 403 ``org_suspended``, before billing reads lapsed."""
    billing.suspend("billing")

    response = owner.post(f"{project}/flags", json={**BOOLEAN_FLAG, "key": "other"})

    assert response.status_code == HTTPStatus.PAYMENT_REQUIRED
    _assert_billing_lapsed(response.json())


def test_a_suspension_for_another_cause_keeps_its_own_error(
    billing: OrgBilling, owner: TestClient, project: str
) -> None:
    """An entitled org suspended by an operator is refused with ``org_suspended``, not a billing error."""
    billing.suspend("operator")

    response = owner.post(f"{project}/flags", json={**BOOLEAN_FLAG, "key": "other"})

    assert response.status_code == HTTPStatus.FORBIDDEN
    assert response.json()["error_code"] == "org_suspended"


def test_an_outsider_learns_nothing_about_a_lapsed_org(
    billing: OrgBilling, client_for: Callable[[str], TestClient], project: str
) -> None:
    """A non-member's write to a lapsed org is the same 404 as for any org it cannot see."""
    billing.put("unpaid")

    response = client_for(OUTSIDER).post(f"{project}/flags", json={**BOOLEAN_FLAG, "key": "other"})

    assert response.status_code == HTTPStatus.NOT_FOUND


def test_the_openapi_document_lists_billing_lapsed_on_writes_only(owner: TestClient) -> None:
    """Write operations document the 402 ``billing_lapsed`` response; reads and evaluation do not."""
    paths = owner.get("/openapi.json").json()["paths"]
    projects = paths["/v1/orgs/{org_id}/projects"]
    flag_environment = paths["/v1/orgs/{org_id}/projects/{project_key}/flags/{flag_key}/environments/{environment_key}"]
    evaluate = paths["/v1/orgs/{org_id}/projects/{project_key}/environments/{environment_key}/evaluate"]
    lapsed = str(HTTPStatus.PAYMENT_REQUIRED.value)

    assert lapsed in projects["post"]["responses"]
    assert BILLING_LAPSED_ERROR_CODE in projects["post"]["responses"][lapsed]["description"]
    assert lapsed in flag_environment["put"]["responses"]
    assert lapsed not in projects["get"]["responses"]
    assert lapsed not in evaluate["post"]["responses"]
    assert lapsed not in paths["/v1/evaluate"]["post"]["responses"]


@pytest.mark.parametrize(("user", "role"), [(OWNER, "owner"), (ADMIN, "admin")])
@pytest.mark.parametrize("cause", ["billing", "operator"])
def test_a_suspended_org_can_revoke_an_sdk_key(  # noqa: PLR0913, PLR0917
    tenancy: Tenancy,
    client_for: Callable[[str], TestClient],
    billing: OrgBilling,
    minted: MintedKey,
    sdk: TestClient,
    user: str,
    role: OrgRole,
    cause: SuspensionCause,
) -> None:
    """An owner or admin of a suspended org revokes a leaked SDK key, and the key stops working."""
    caller = client_for(OWNER) if role == "owner" else _member(tenancy, client_for, billing.org, user, role)
    if cause == "billing":
        billing.put("unpaid")
    billing.suspend(cause)

    response = caller.post(minted.revoke_path)
    snapshot = sdk.get("/v1/config", headers={"Authorization": f"Bearer {minted.secret}"})

    assert response.status_code == HTTPStatus.OK
    assert response.json()["revoked_at"] is not None
    assert snapshot.status_code == HTTPStatus.UNAUTHORIZED


@pytest.mark.parametrize("status", ["unpaid", "paused"])
def test_a_lapsed_org_can_revoke_an_sdk_key(
    billing: OrgBilling, owner: TestClient, minted: MintedKey, status: SubscriptionStatus
) -> None:
    """A lapsed org that was never suspended revokes a key instead of getting ``billing_lapsed``."""
    billing.put(status)

    response = owner.post(minted.revoke_path)

    assert response.status_code == HTTPStatus.OK
    assert response.json()["revoked_at"] is not None


def test_a_viewer_of_a_suspended_org_still_cannot_revoke(
    tenancy: Tenancy, client_for: Callable[[str], TestClient], billing: OrgBilling, minted: MintedKey
) -> None:
    """The suspension exemption keeps the role check: a viewer's revoke is 403 ``FORBIDDEN``."""
    viewer = _member(tenancy, client_for, billing.org, VIEWER, "viewer")
    billing.put("unpaid")
    billing.suspend("billing")

    response = viewer.post(minted.revoke_path)

    assert response.status_code == HTTPStatus.FORBIDDEN
    assert response.json()["error_code"] == "FORBIDDEN"


@pytest.mark.parametrize("cause", ["billing", "operator"])
def test_a_suspended_org_member_can_evaluate(
    billing: OrgBilling, owner: TestClient, project: str, cause: SuspensionCause
) -> None:
    """The member evaluate route, a ``POST`` declaring only ``data:read``, answers in a suspended org."""
    if cause == "billing":
        billing.put("unpaid")
    billing.suspend(cause)

    response = owner.post(
        f"{project}/environments/{ENVIRONMENT}/evaluate",
        json={"flag_key": FLAG, "context": {"targetingKey": "user-1"}},
    )

    assert response.status_code == HTTPStatus.OK
    assert response.json()["value"] is True


def test_a_suspended_org_still_cannot_mint_an_sdk_key(billing: OrgBilling, owner: TestClient, project: str) -> None:
    """Minting stays a management write: a billing-suspended org gets 402 ``billing_lapsed``."""
    keys = f"{project}/environments/{ENVIRONMENT}/sdk-keys"
    billing.put("unpaid")
    billing.suspend("billing")

    lapsed = owner.post(keys, json={"kind": "server", "name": "New"})

    assert lapsed.status_code == HTTPStatus.PAYMENT_REQUIRED
    _assert_billing_lapsed(lapsed.json())


def test_an_operator_suspended_org_still_cannot_mint_an_sdk_key(
    billing: OrgBilling, owner: TestClient, project: str
) -> None:
    """An entitled org an operator suspended gets ``org_suspended`` for a mint, not a billing error."""
    billing.suspend("operator")

    response = owner.post(f"{project}/environments/{ENVIRONMENT}/sdk-keys", json={"kind": "server", "name": "New"})

    assert response.status_code == HTTPStatus.FORBIDDEN
    assert response.json()["error_code"] == "org_suspended"


def test_the_openapi_document_does_not_list_billing_lapsed_on_revoke(owner: TestClient) -> None:
    """Revoking never answers ``billing_lapsed``, so its operation does not document the 402."""
    paths = owner.get("/openapi.json").json()["paths"]
    revoke = paths["/v1/orgs/{org_id}/projects/{project_key}/environments/{environment_key}/sdk-keys/{key_id}/revoke"]
    mint = paths["/v1/orgs/{org_id}/projects/{project_key}/environments/{environment_key}/sdk-keys"]
    lapsed = str(HTTPStatus.PAYMENT_REQUIRED.value)

    assert lapsed not in revoke["post"]["responses"]
    assert lapsed in mint["post"]["responses"]
