"""The staging isolation table covers exactly the org-scoped routes the application serves."""

import pytest
from fastapi import FastAPI
from webbpulse.e2e.isolation import fastapi_routes

from e2e.isolation_cases import CASE_SHAPES, EXCLUDED_ROUTES, ORG_PATH, org_slug


def _org_scoped(application: FastAPI) -> frozenset[tuple[str, str]]:
    """The application's routes under the tenant path.

    Args:
        application: The application.

    Returns:
        Each route as `(METHOD, path)`.
    """
    return frozenset(route for route in fastapi_routes(application) if route[1].startswith(ORG_PATH))


def test_every_org_scoped_route_has_a_staging_case(application: FastAPI) -> None:
    """A new org-scoped route fails here until it has a staging case or a stated exclusion.

    Args:
        application: The application over the test tables.
    """
    cased = {(shape.method, shape.path) for shape in CASE_SHAPES}

    assert sorted(_org_scoped(application) - cased - EXCLUDED_ROUTES.keys()) == []


def test_every_staging_case_is_a_served_route(application: FastAPI) -> None:
    """A case for a route the application no longer serves would probe a 404 and prove nothing.

    Args:
        application: The application over the test tables.
    """
    served = _org_scoped(application) | {("DELETE", ORG_PATH)}

    assert sorted({(shape.method, shape.path) for shape in CASE_SHAPES} - served) == []


@pytest.mark.parametrize("run_id", ["52056052262-1", "x" * 80, "Run_ID.With Spaces"])
def test_an_org_slug_is_valid_and_unique(run_id: str) -> None:
    """Every run id gives a lowercase slug of 3 to 40 characters, different on each call.

    Args:
        run_id: The run id.
    """
    first, second = org_slug(run_id, "a"), org_slug(run_id, "a")

    assert first != second
    assert 3 <= len(first) <= 40
    assert first.replace("-", "").isalnum()
    assert first == first.lower()
    assert "--" not in first
