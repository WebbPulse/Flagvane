"""Repositories over the DynamoDB tables Terraform names in the settings."""

from webbpulse.dynamodb import Repository


def physical_repository(physical_name: str) -> Repository:
    """Build a repository over a table whose physical name is already resolved.

    The settings carry the names Terraform gave the tables, so the environment's
    ``DYNAMODB_TABLE_PREFIX`` is never applied a second time.

    Args:
        physical_name: The table's full name, such as ``flagvane-staging-directory``.

    Returns:
        A repository bound to exactly that table.
    """
    return Repository(physical_name, prefix="")
