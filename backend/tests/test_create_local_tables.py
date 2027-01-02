"""Tests for the DynamoDB Local table bootstrap script."""

from typing import Any

import pytest
from webbpulse.dynamodb import RealAwsRefused
from webbpulse.ops.tables import EndpointRefused, identity_table_specs

from app.config import Settings
from scripts.create_local_tables import bootstrap, seed_local_user

FLAGS_TABLE = "flagvane-bootstrap-flags"
DIRECTORY_TABLE = "flagvane-bootstrap-directory"
SDK_KEYS_TABLE = "flagvane-bootstrap-sdk-keys"


@pytest.fixture
def settings() -> Settings:
    """Settings that name the tables the bootstrap creates.

    Returns:
        The settings.
    """
    return Settings(
        environment="test",
        flags_table=FLAGS_TABLE,
        directory_table=DIRECTORY_TABLE,
        sdk_keys_table=SDK_KEYS_TABLE,
    )


def test_bootstrap_creates_every_table_with_its_keys_indexes_and_ttl(
    dynamodb_resource: Any,
    settings: Settings,
) -> None:
    """The flags, directory and SDK keys tables come out shaped as Terraform declares them."""
    client = dynamodb_resource.meta.client

    created = bootstrap(client, settings, allow_aws=True)

    assert created == [FLAGS_TABLE, DIRECTORY_TABLE, SDK_KEYS_TABLE]
    flags = client.describe_table(TableName=FLAGS_TABLE)["Table"]
    assert [key["AttributeName"] for key in flags["KeySchema"]] == ["pk", "sk"]
    assert [index["IndexName"] for index in flags["GlobalSecondaryIndexes"]] == ["GSI1"]
    directory_ttl = client.describe_time_to_live(TableName=DIRECTORY_TABLE)["TimeToLiveDescription"]
    assert directory_ttl["AttributeName"] == "expires_at"
    assert directory_ttl["TimeToLiveStatus"] == "ENABLED"
    sdk_keys = client.describe_table(TableName=SDK_KEYS_TABLE)["Table"]
    assert [key["AttributeName"] for key in sdk_keys["KeySchema"]] == ["key_hash"]
    assert sorted(index["IndexName"] for index in sdk_keys["GlobalSecondaryIndexes"]) == [
        "tenant_id-created_at-index",
        "user_id-created_at-index",
    ]


def test_bootstrap_rerun_leaves_existing_tables_alone(
    dynamodb_resource: Any,
    settings: Settings,
) -> None:
    """A second run creates nothing, so the bootstrap is safe to repeat."""
    client = dynamodb_resource.meta.client
    bootstrap(client, settings, allow_aws=True)

    assert bootstrap(client, settings, allow_aws=True) == []


def test_bootstrap_refuses_a_real_aws_endpoint(
    dynamodb_resource: Any,
    settings: Settings,
) -> None:
    """Without allow_aws the script will not create tables against AWS itself."""
    with pytest.raises(RealAwsRefused):
        bootstrap(dynamodb_resource.meta.client, settings)


def test_bootstrap_creates_the_identity_tables_when_sign_in_is_on(
    dynamodb_resource: Any,
    settings: Settings,
) -> None:
    """A signed-in local stack also gets every table the identity routes read, under their prefix."""
    signed_in = settings.model_copy(update={"identity_enabled": True, "identity_table_prefix": "flagvane-bootstrap"})

    created = bootstrap(dynamodb_resource.meta.client, signed_in, allow_aws=True)

    identity = [spec.table_name("flagvane-bootstrap") for spec in identity_table_specs()]
    assert created == [FLAGS_TABLE, DIRECTORY_TABLE, SDK_KEYS_TABLE, *identity]


def test_no_user_is_seeded_while_sign_in_is_off(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    """A default local stack has no identity tables, so a named user is left alone."""
    monkeypatch.setenv("E2E_USER_EMAIL", "local@example.com")

    assert seed_local_user(settings, "http://127.0.0.1:8001", "us-west-2") is False


def test_the_local_user_is_never_seeded_into_aws(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    """The seeder refuses an AWS endpoint."""
    monkeypatch.setenv("E2E_USER_EMAIL", "local@example.com")
    monkeypatch.setenv("E2E_USER_PASSWORD", "correct horse battery staple 42")
    signed_in = settings.model_copy(update={"identity_enabled": True})

    with pytest.raises(EndpointRefused):
        seed_local_user(signed_in, "https://dynamodb.us-west-2.amazonaws.com", "us-west-2")
