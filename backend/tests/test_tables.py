"""Table names resolve once: the physical names in the settings survive ``DYNAMODB_TABLE_PREFIX``."""

import asyncio
from collections.abc import Iterator
from datetime import UTC, datetime
from http import HTTPStatus

import pytest
from fastapi.testclient import TestClient
from webbpulse.billing.metering import MeterEventGateway, UsageBatch

from app import usage_reporter
from app.config import get_settings
from app.erasure import OrgEraser
from app.main import create_app
from app.routes import caller_claims
from app.tables import physical_repository
from app.usage import EVALUATIONS_METER, usage_counter
from app.usage_reporter import deployed_runtime
from tests.conftest import DIRECTORY_TABLE, FLAGS_TABLE, IDENTITY_PREFIX, OWNER, SDK_KEYS_TABLE, Tenancy, _test_claims
from tests.test_usage_reporter import FakeMeterEvents

PHYSICAL_NAMES = (FLAGS_TABLE, DIRECTORY_TABLE, SDK_KEYS_TABLE)


@pytest.fixture
def prefixed_environment(monkeypatch: pytest.MonkeyPatch, tenancy: Tenancy) -> Iterator[Tenancy]:
    """Set the estate-wide table prefix the deployed Lambda carries, over the moto tables.

    Args:
        monkeypatch: Sets ``DYNAMODB_TABLE_PREFIX``.
        tenancy: The moto tables, created under their physical names.

    Yields:
        The tables.
    """
    monkeypatch.setenv("DYNAMODB_TABLE_PREFIX", IDENTITY_PREFIX)
    get_settings.cache_clear()
    yield tenancy
    get_settings.cache_clear()


@pytest.mark.parametrize("physical_name", PHYSICAL_NAMES)
@pytest.mark.usefixtures("prefixed_environment")
def test_a_physical_name_is_used_as_is(physical_name: str) -> None:
    """The prefix in the environment is not prepended to a name that already carries it."""
    assert physical_repository(physical_name).table_name == physical_name


@pytest.mark.usefixtures("prefixed_environment")
def test_the_default_application_creates_and_lists_an_org() -> None:
    """With only the settings to go on, org creation and listing reach the configured tables."""
    application = create_app()
    application.dependency_overrides[caller_claims] = _test_claims
    with TestClient(application, headers={"x-test-user": OWNER}) as client:
        created = client.post("/v1/orgs", json={"name": "Acme", "slug": "acme"})
        listed = client.get("/me/orgs")

    assert created.status_code == HTTPStatus.CREATED
    assert listed.status_code == HTTPStatus.OK
    assert [org["slug"] for org in listed.json()] == ["acme"]


@pytest.mark.usefixtures("prefixed_environment")
def test_the_eraser_targets_the_configured_tables() -> None:
    """The eraser built from the settings erases from the tables Terraform named."""
    settings = get_settings()
    eraser = OrgEraser.from_settings(settings)

    assert eraser._flags.table_name == settings.flags_table
    assert eraser._sdk_keys.table_name == settings.sdk_keys_table


@pytest.fixture
def reporter_runtime_builder(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Let the deployed usage reporter runtime build without Stripe parameters.

    Args:
        monkeypatch: Replaces the Stripe meter event gateway builder.

    Yields:
        Nothing; the runtime cache is cleared before and after.
    """

    def gateway() -> MeterEventGateway:
        """Stand in for the Stripe gateway with a fake that only records.

        Returns:
            The fake meter event API.
        """
        return FakeMeterEvents()

    monkeypatch.setattr(usage_reporter, "build_meter_gateway", gateway)
    deployed_runtime.cache_clear()
    yield
    deployed_runtime.cache_clear()


@pytest.mark.usefixtures("reporter_runtime_builder")
def test_the_usage_reporter_reads_the_configured_tables(prefixed_environment: Tenancy) -> None:
    """The deployed reporter counts in the flags table and lists metered orgs from the directory Terraform named."""
    tenancy = prefixed_environment
    org_id = tenancy.create_org("acme")
    asyncio.run(tenancy.directory.set_metered(org_id, metered=True))
    hour = datetime(2026, 12, 10, 14, tzinfo=UTC)
    batch = UsageBatch(
        org_id=org_id,
        meter=EVALUATIONS_METER,
        batch_id="test:acme",
        value=7,
        event_count=7,
        window_start=hour,
    )
    runtime = deployed_runtime()

    asyncio.run(runtime.counter.add(batch))

    assert asyncio.run(runtime.directory.metered_org_ids()) == (org_id,)
    assert asyncio.run(usage_counter(tenancy.flags).window_total(org_id, EVALUATIONS_METER, hour)) == 7
