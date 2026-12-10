"""Tests for the flag store's tenant isolation and optimistic concurrency, below the HTTP layer."""

import asyncio

import pytest
from webbpulse.dynamodb import ConditionFailed
from webbpulse.tenancy.core import OrgContext

from app.models import (
    EnvironmentCreate,
    FlagCreate,
    FlagDefaults,
    FlagEnvironmentUpdate,
    ProjectCreate,
    ProjectUpdate,
    Serve,
    Targeting,
    Variation,
)
from app.store import FLAG_CONFIG, TARGETING, NotFoundError
from tests.conftest import OUTSIDER, OWNER, Tenancy


def _context(tenancy: Tenancy, slug: str, user_id: str) -> OrgContext:
    """Create an org and return its owner's context.

    Args:
        tenancy: The test tables and stores.
        slug: The org's slug.
        user_id: The owner.

    Returns:
        The owner's context in the new org.
    """
    org = asyncio.run(tenancy.directory.create_org(slug=slug, name=slug, owner_user_id=user_id))
    return OrgContext(org=org, user_id=user_id, role="owner")


def test_another_orgs_project_is_not_found_in_the_repository(tenancy: Tenancy) -> None:
    """The store reads only the caller's org: the same key in another org is not found."""
    acme = _context(tenancy, "acme", OWNER)
    rival = _context(tenancy, "rival", OUTSIDER)
    asyncio.run(tenancy.store.create_project(acme, ProjectCreate(key="web", name="Web")))

    with pytest.raises(NotFoundError):
        asyncio.run(tenancy.store.get_project(rival, "web"))
    page = asyncio.run(tenancy.store.list_projects(rival, cursor=None, limit=50, include_archived=True))
    assert page.items == ()


def test_every_stored_key_leads_with_the_org(tenancy: Tenancy) -> None:
    """Every item the store writes is partitioned under the caller's org id."""
    acme = _context(tenancy, "acme", OWNER)
    asyncio.run(tenancy.store.create_project(acme, ProjectCreate(key="web", name="Web")))

    items = tenancy.flags.table.scan()["Items"]

    assert {str(item["pk"]) for item in items} == {f"{acme.org_id}#MEMBER", f"{acme.org_id}#PROJECT"}


def test_a_racing_write_loses_with_a_conflict(tenancy: Tenancy) -> None:
    """When another write lands between the read and the write, the conditional write refuses."""
    acme = _context(tenancy, "acme", OWNER)
    store = tenancy.store
    asyncio.run(store.create_project(acme, ProjectCreate(key="web", name="Web")))
    stale = asyncio.run(store.get_project(acme, "web"))
    asyncio.run(store.update_project(acme, "web", ProjectUpdate(version=1, name="First")))

    with pytest.raises(ConditionFailed):
        asyncio.run(
            store.table.put_versioned(
                acme, "PROJECT", "web", {"doc": stale.model_dump_json(), "version": 2}, expected_version=1
            )
        )


def test_targeting_is_stored_in_its_own_attribute(tenancy: Tenancy) -> None:
    """A flag configuration's targeting is kept apart from the rest, as the one sealable payload."""
    acme = _context(tenancy, "acme", OWNER)
    store = tenancy.store
    asyncio.run(store.create_project(acme, ProjectCreate(key="web", name="Web")))
    asyncio.run(store.create_environment(acme, "web", EnvironmentCreate(key="prod", name="Prod")))
    asyncio.run(
        store.create_flag(
            acme,
            "web",
            FlagCreate(
                key="f",
                name="F",
                kind="boolean",
                variations=[Variation(value=True), Variation(value=False)],
                defaults=FlagDefaults(on_variation=0, off_variation=1),
            ),
        )
    )
    targeting = Targeting(fallthrough=Serve(variation=0))
    asyncio.run(
        store.put_flag_environment(
            acme, "web", "f", "prod", FlagEnvironmentUpdate(version=0, on=True, targeting=targeting)
        )
    )

    item = tenancy.flags.get({"pk": f"{acme.org_id}#{FLAG_CONFIG}#web#prod", "sk": "f"})

    assert item is not None
    assert Targeting.model_validate_json(str(item[TARGETING])) == targeting
    assert TARGETING not in str(item["doc"])
