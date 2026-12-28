"""The console routes the page objects open, mirroring `frontend/src/routes.ts`."""

import re
from urllib.parse import quote


def project_path(org_id: str, project_key: str) -> str:
    """The path of a project's flag list.

    Args:
        org_id: The org id.
        project_key: The project key.

    Returns:
        The path.
    """
    return f"/orgs/{quote(org_id, safe='')}/projects/{quote(project_key, safe='')}"


def new_flag_path(org_id: str, project_key: str) -> str:
    """The path of the form creating a flag in a project.

    Args:
        org_id: The org id.
        project_key: The project key.

    Returns:
        The path.
    """
    return f"{project_path(org_id, project_key)}/flags/new"


def archived_flags_path(org_id: str, project_key: str) -> str:
    """The path of a project's archived flags.

    Args:
        org_id: The org id.
        project_key: The project key.

    Returns:
        The path.
    """
    return f"{project_path(org_id, project_key)}/flags/archived"


def environments_path(org_id: str, project_key: str) -> str:
    """The path of a project's environments.

    Args:
        org_id: The org id.
        project_key: The project key.

    Returns:
        The path.
    """
    return f"{project_path(org_id, project_key)}/environments"


def sdk_keys_path(org_id: str, project_key: str) -> str:
    """The path of a project's SDK keys.

    Args:
        org_id: The org id.
        project_key: The project key.

    Returns:
        The path.
    """
    return f"{project_path(org_id, project_key)}/sdk-keys"


def flag_path(org_id: str, project_key: str, flag_key: str) -> str:
    """The path of a flag's edit page.

    Args:
        org_id: The org id.
        project_key: The project key.
        flag_key: The flag key.

    Returns:
        The path.
    """
    return f"{project_path(org_id, project_key)}/flags/{quote(flag_key, safe='')}"


def flag_targeting_path(org_id: str, project_key: str, flag_key: str, environment_key: str) -> str:
    """The path of the page editing a flag's targeting in one environment.

    Args:
        org_id: The org id.
        project_key: The project key.
        flag_key: The flag key.
        environment_key: The environment key.

    Returns:
        The path.
    """
    return f"{flag_path(org_id, project_key, flag_key)}/environments/{quote(environment_key, safe='')}"


def ends_with(path: str) -> re.Pattern[str]:
    """A URL pattern matching any origin followed by exactly this path.

    Args:
        path: The path.

    Returns:
        The pattern, for `Page.wait_for_url`.
    """
    return re.compile(rf"^https?://[^/]+{re.escape(path)}/?$")
