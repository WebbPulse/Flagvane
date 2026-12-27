"""Cross-tenant isolation against the deployed stack: two throwaway orgs, each refused the other's resources.

The unit suite proves the application in process. This proves the deployment: the gateway, the
JWT authorizer and the function together, with two ephemeral users each owning one org. Both
users are created through the shared admin-only ephemeral route and deleted at the end, so the
run shares no account with any other.
"""

from collections.abc import Iterator
from datetime import UTC, datetime
from http import HTTPStatus
from typing import Final

import pytest
from webbpulse.e2e import E2EEnvironment, EphemeralUser
from webbpulse.e2e.client import E2EClient
from webbpulse.e2e.ephemeral import attempt_ephemeral_user, describe_delete_failure
from webbpulse.e2e.identity import login
from webbpulse.e2e.isolation import Tenant, assert_isolated, run_isolation
from webbpulse.e2e.xdist import worker_id
from webbpulse.tenancy.core import Org

from e2e.isolation_cases import SeededOrg, build_cases, org_slug, seed_org

pytestmark = pytest.mark.e2e_writes

NO_EPHEMERAL_USERS: Final = (
    "No ephemeral e2e user could be created, so there is no second tenant to probe with. Staging "
    "needs IDENTITY_EPHEMERAL_USERS_ENABLED on the function, kms:Sign on the identity signing key "
    "for the e2e role, and E2E_KMS_KEY_ID, E2E_ISSUER and E2E_AUDIENCE on the staging Environment."
)


def create_org(client: E2EClient, slug: str) -> Org:
    """Create an org as the signed-in user and read it back as the kit's org type.

    Args:
        client: The owner's client.
        slug: The new org's slug.

    Returns:
        The org.

    Raises:
        RuntimeError: When the create is refused.
    """
    response = client.post("/v1/orgs", json={"name": f"Isolation {slug}", "slug": slug})
    if response.status_code != HTTPStatus.CREATED:
        msg = f"POST /v1/orgs answered {response.status_code}: {response.text[:300]}"
        raise RuntimeError(msg)
    body = response.json()
    return Org.model_validate(
        {
            "org_id": body["org_id"],
            "slug": body["slug"],
            "name": body["name"],
            "status": body["status"],
            "created_at": datetime.now(UTC),
        }
    )


@pytest.fixture(scope="session")
def second_ephemeral_user(
    request: pytest.FixtureRequest,
    e2e_env: E2EEnvironment,
    anon: E2EClient,
    admin_mint_token: str,
    ephemeral_user: EphemeralUser | None,
) -> Iterator[EphemeralUser]:
    """A second throwaway user beside the shared fixture's, deleted at session end.

    Args:
        request: The pytest request, for the worker id and teardown warnings.
        e2e_env: The environment under test.
        anon: The anonymous client.
        admin_mint_token: The admin token that authorises the ephemeral route.
        ephemeral_user: The shared fixture's user; without it the run cannot make a second.

    Yields:
        The user.
    """
    if ephemeral_user is None or not admin_mint_token:
        pytest.skip(NO_EPHEMERAL_USERS)
    attempt = attempt_ephemeral_user(
        anon, run_id=f"{e2e_env.run_id}-{worker_id(request.config)}-b", admin_token=admin_mint_token
    )
    if isinstance(attempt, str):
        pytest.skip(f"{NO_EPHEMERAL_USERS} {attempt}")
    try:
        yield attempt
    finally:
        failure = describe_delete_failure(anon, attempt, admin_token=admin_mint_token)
        if failure:
            request.config.issue_config_time_warning(
                UserWarning(f"The second ephemeral e2e user {attempt.user_id} could not be deleted: {failure}"),
                stacklevel=2,
            )


@pytest.fixture(scope="session")
def tenants(
    request: pytest.FixtureRequest,
    e2e_env: E2EEnvironment,
    anon: E2EClient,
    ephemeral_user: EphemeralUser | None,
    second_ephemeral_user: EphemeralUser,
) -> Iterator[tuple[Tenant, ...]]:
    """Two tenants, each an ephemeral user signed in and owning a fresh org, deleted at the end.

    Args:
        request: The pytest request, for teardown warnings.
        e2e_env: The environment under test.
        anon: The anonymous client.
        ephemeral_user: The shared fixture's user, the first tenant's owner.
        second_ephemeral_user: The second tenant's owner.

    Yields:
        The tenants.
    """
    if ephemeral_user is None:
        pytest.skip(NO_EPHEMERAL_USERS)
    built: list[Tenant] = []
    for label, user in (("a", ephemeral_user), ("b", second_ephemeral_user)):
        session = login(anon, user.credentials.email, user.credentials.password)
        org = create_org(session.client, org_slug(e2e_env.run_id, label))
        built.append(Tenant(org=org, owner_user_id=user.user_id, requester=session.client, markers=(org.name,)))
    try:
        yield tuple(built)
    finally:
        for tenant in built:
            response = tenant.requester.request("DELETE", f"/v1/orgs/{tenant.org.org_id}")
            if response.status_code not in {HTTPStatus.OK, HTTPStatus.NOT_FOUND}:
                request.config.issue_config_time_warning(
                    UserWarning(f"Deleting isolation org {tenant.org.org_id} answered {response.status_code}."),
                    stacklevel=2,
                )


def test_no_org_reaches_another_orgs_resources(tenants: tuple[Tenant, ...]) -> None:
    """Every org-scoped route, sent by each org at the other's resources, answers 403 or 404 and leaks nothing.

    Args:
        tenants: Two orgs, each with its owner's signed-in client.
    """
    seeded: dict[str, SeededOrg] = {
        tenant.org.org_id: seed_org(tenant.requester, tenant.org.org_id) for tenant in tenants
    }

    assert_isolated(run_isolation(build_cases(lambda tenant: seeded[tenant.org.org_id]), tenants))
