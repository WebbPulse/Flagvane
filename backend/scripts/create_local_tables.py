"""Create the Flagvane tables in DynamoDB Local, shaped as `terraform/dynamodb.tf` declares them."""

from __future__ import annotations

import argparse
import dataclasses
import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Final

import boto3
from webbpulse.dynamodb import IndexSpec, KeyAttribute, TableSpec, create_tables
from webbpulse.identity.api_keys import API_KEY_TABLE

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import Settings, get_settings

if TYPE_CHECKING:
    from collections.abc import Sequence

    from botocore.client import BaseClient

DEFAULT_ENDPOINT_URL: Final = "http://127.0.0.1:8001"
DEFAULT_REGION: Final = "us-west-2"


def table_specs(settings: Settings) -> tuple[TableSpec, ...]:
    """Build the flags, directory and SDK keys table specs under the configured names.

    Args:
        settings: The settings whose table names the specs take.

    Returns:
        The specs, in the order Terraform declares the tables.
    """
    flags = TableSpec(
        logical_name=settings.flags_table,
        partition_key=KeyAttribute("pk"),
        sort_key=KeyAttribute("sk"),
        gsis=(IndexSpec(name="GSI1", hash_key=KeyAttribute("gsi1pk"), range_key=KeyAttribute("gsi1sk")),),
    )
    directory = TableSpec(
        logical_name=settings.directory_table,
        partition_key=KeyAttribute("pk"),
        sort_key=KeyAttribute("sk"),
        ttl_attribute="expires_at",
    )
    sdk_keys = dataclasses.replace(API_KEY_TABLE, logical_name=settings.sdk_keys_table)
    return (flags, directory, sdk_keys)


def bootstrap(client: BaseClient, settings: Settings, *, allow_aws: bool = False) -> list[str]:
    """Create every Flagvane table that is missing and converge its TTL.

    Args:
        client: A DynamoDB client pointed at DynamoDB Local.
        settings: The settings naming the tables.
        allow_aws: Permit an AWS endpoint, which only a moto-backed test needs.

    Returns:
        The names of the tables this call created.
    """
    return create_tables(client, table_specs(settings), "", allow_aws=allow_aws)


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parse the endpoint and region of the local DynamoDB.

    Args:
        argv: The arguments, or None to read the process's own.

    Returns:
        The parsed arguments.
    """
    parser = argparse.ArgumentParser(description="Create the Flagvane tables in DynamoDB Local")
    parser.add_argument(
        "--endpoint-url",
        default=os.environ.get("AWS_ENDPOINT_URL_DYNAMODB", DEFAULT_ENDPOINT_URL),
    )
    parser.add_argument("--region", default=os.environ.get("AWS_DEFAULT_REGION", DEFAULT_REGION))
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> None:
    """Create the tables named by the environment's settings and report each one.

    Args:
        argv: The arguments, or None to read the process's own.
    """
    arguments = parse_args(argv)
    os.environ.setdefault("AWS_ACCESS_KEY_ID", "local")
    os.environ.setdefault("AWS_SECRET_ACCESS_KEY", "local")
    client = boto3.client("dynamodb", endpoint_url=arguments.endpoint_url, region_name=arguments.region)
    settings = get_settings()
    created = set(bootstrap(client, settings))
    for spec in table_specs(settings):
        state = "created" if spec.logical_name in created else "exists"
        sys.stdout.write(f"{state} {spec.logical_name}\n")


if __name__ == "__main__":
    main()
