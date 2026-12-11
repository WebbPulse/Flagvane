"""Tests for the DynamoDB Local table bootstrap script."""

from typing import Any

import pytest
from webbpulse.dynamodb import RealAwsRefused

from app.config import Settings
from scripts.create_local_tables import bootstrap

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
    dynamodb_resource: Any,  # noqa: ANN401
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
    dynamodb_resource: Any,  # noqa: ANN401
    settings: Settings,
) -> None:
    """A second run creates nothing, so the bootstrap is safe to repeat."""
    client = dynamodb_resource.meta.client
    bootstrap(client, settings, allow_aws=True)

    assert bootstrap(client, settings, allow_aws=True) == []


def test_bootstrap_refuses_a_real_aws_endpoint(
    dynamodb_resource: Any,  # noqa: ANN401
    settings: Settings,
) -> None:
    """Without allow_aws the script will not create tables against AWS itself."""
    with pytest.raises(RealAwsRefused):
        bootstrap(dynamodb_resource.meta.client, settings)
