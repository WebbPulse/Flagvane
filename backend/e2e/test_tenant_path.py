"""The deployed tenant data path: an org's flag written, listed and read back through the SDK routes.

Staging writes the whole path as the run's user, a throwaway org with a project, an
environment, a switched-on flag and a server SDK key, reads it back through `GET /v1/config`
and `POST /v1/evaluate`, and deletes the org. A missing prerequisite fails instead of skipping.

Production makes no write. It reads the durable synthetic org named in `e2e.tenant_path`: its
flag through `GET /v1/config` with a client SDK key, and the org and flag lists as the
signed-in read-only e2e user. FLAG-124 seeds that org and its credentials.

Every case is report-only until CI-calibrated (FLAG-125): a failure is recorded as XFAIL and
does not fail the run.
"""

import os
from collections.abc import Iterator
from http import HTTPStatus
from typing import Final

import pytest
from webbpulse.e2e import E2EEnvironment
from webbpulse.e2e.client import E2EClient
from webbpulse.e2e.identity import IdentitySession

from e2e.isolation_cases import create_org, org_slug
from e2e.tenant_path import (
    PRODUCTION_FLAG_KEY,
    PRODUCTION_ORG_SLUG,
    PRODUCTION_PROJECT_KEY,
    SDK_KEY_VARIABLE,
    TenantPath,
    evaluate_flag,
    find_listed_org,
    read_flag_from_config,
    require_listed_flag,
    seed_tenant_path,
)

REPORT_ONLY: Final = pytest.mark.xfail(
    reason="FLAG-118 tenant-path cases are report-only until CI-calibrated; FLAG-125 makes them gating.",
    strict=False,
)

pytestmark = REPORT_ONLY

PRODUCTION_ONLY: Final = (
    "Only production holds the durable synthetic org; staging walks the whole path in its write cases."
)


@pytest.fixture(scope="module")
def staged_path(request: pytest.FixtureRequest, e2e_env: E2EEnvironment, api: E2EClient) -> Iterator[TenantPath]:
    """A throwaway org of the run's user holding a switched-on flag and a server SDK key, deleted afterwards.

    Args:
        request: The pytest request, for teardown warnings.
        e2e_env: The run's environment.
        api: The run's signed-in client.

    Yields:
        The seeded path.
    """
    org = create_org(api, org_slug(e2e_env.run_id, "path"))
    try:
        yield seed_tenant_path(api, org.org_id)
    finally:
        response = api.request("DELETE", f"/v1/orgs/{org.org_id}")
        if response.status_code not in {HTTPStatus.OK, HTTPStatus.NOT_FOUND}:
            request.config.issue_config_time_warning(
                UserWarning(f"Deleting tenant-path org {org.org_id} answered {response.status_code}."),
                stacklevel=2,
            )


@pytest.mark.e2e_writes
def test_a_new_flag_reads_back_through_the_sdk_routes(staged_path: TenantPath, anon: E2EClient) -> None:
    """The new SDK key's config snapshot carries the new flag, and evaluating it serves `True`.

    Args:
        staged_path: The seeded org, flag and SDK key.
        anon: The anonymous client; the SDK key is the only credential sent.
    """
    read_flag_from_config(anon, staged_path.sdk_key, staged_path.flag_key)
    evaluate_flag(anon, staged_path.sdk_key, staged_path.flag_key)


@pytest.mark.e2e_writes
def test_a_new_org_and_flag_list_for_their_owner(staged_path: TenantPath, api: E2EClient) -> None:
    """The owner's org list carries the new org, and its project's flag list carries the new flag.

    Args:
        staged_path: The seeded org, flag and SDK key.
        api: The owner's signed-in client.
    """
    find_listed_org(api, org_id=staged_path.org_id)
    require_listed_flag(api, staged_path.org_id, staged_path.project_key, staged_path.flag_key)


def test_the_synthetic_flag_reads_back_through_config(e2e_env: E2EEnvironment, anon: E2EClient) -> None:
    """The synthetic environment's client SDK key reads the synthetic flag from its config snapshot.

    Args:
        e2e_env: The run's environment.
        anon: The anonymous client; the SDK key is the only credential sent.
    """
    if not e2e_env.is_production:
        pytest.skip(PRODUCTION_ONLY)
    sdk_key = os.environ.get(SDK_KEY_VARIABLE, "").strip()
    if not sdk_key:
        pytest.fail(
            f"{SDK_KEY_VARIABLE} is unset, so the synthetic org's config cannot be read. "
            "FLAG-124 seeds the key and PLAT-895 passes it into the suite."
        )
    read_flag_from_config(anon, sdk_key, PRODUCTION_FLAG_KEY)


@pytest.mark.e2e_signed_in_read_only
def test_the_synthetic_org_and_flag_list_for_the_e2e_user(
    e2e_env: E2EEnvironment, user_session: IdentitySession
) -> None:
    """The signed-in e2e user's org list carries the synthetic org, and its project lists the synthetic flag.

    Args:
        e2e_env: The run's environment.
        user_session: The durable e2e user, signed in through a client that refuses every write.
    """
    if not e2e_env.is_production:
        pytest.skip(PRODUCTION_ONLY)
    org_id = find_listed_org(user_session.client, slug=PRODUCTION_ORG_SLUG)
    require_listed_flag(user_session.client, org_id, PRODUCTION_PROJECT_KEY, PRODUCTION_FLAG_KEY)
