"""The page-load budget file parses as the shared gate reads it and names exactly the measured pages."""

from pathlib import Path

from webbpulse.e2e.page_budget import find_budget_file, load_budget_file

from e2e.conftest import CONSOLE_LOGIN_FORM
from e2e.test_page_load_performance import PAGES

E2E_DIR = Path(__file__).resolve().parent.parent / "e2e"


def test_the_budget_file_is_found_above_the_suite_and_parses() -> None:
    """The shared harness finds `backend/page-budget.json` from the suite and reads every ceiling."""
    found = find_budget_file(E2E_DIR)

    assert found is not None
    assert found == E2E_DIR.parent / "page-budget.json"
    assert load_budget_file(found).runs >= 1


def test_every_measured_page_has_a_budget_entry_and_no_entry_is_unmeasured() -> None:
    """A page measured without an entry goes ungated, and an entry without a page fails as not measured."""
    found = find_budget_file(E2E_DIR)
    assert found is not None

    assert sorted(load_budget_file(found).pages) == sorted(case.name for case in PAGES)


def test_every_budgeted_page_gates_on_ready_and_lcp_only() -> None:
    """Each entry sets the two outcome timings and no request-count or depth ceiling."""
    found = find_budget_file(E2E_DIR)
    assert found is not None

    for name, budget in load_budget_file(found).pages.items():
        assert budget.max_ready_ms is not None, name
        assert budget.max_lcp_ms is not None, name
        assert budget.max_requests is None, name
        assert budget.max_depth is None, name


def test_the_login_form_signs_in_on_the_console_sign_in_route() -> None:
    """The form path is the console's sign-in route, which an anonymous visitor is also sent to."""
    assert CONSOLE_LOGIN_FORM.path == "/login"
    assert CONSOLE_LOGIN_FORM.protected_redirect == CONSOLE_LOGIN_FORM.path


def test_the_login_submit_matches_only_the_form_holding_the_password_field() -> None:
    """The signed-in home page has a create-organization form, so the submit must not match it.

    The shared sign-in waits for the submit button to detach. A selector matching any form's
    submit button also matches the create-organization button the org picker renders once the
    org list loads, and the sign-in then times out whenever that list loads first.
    """
    assert CONSOLE_LOGIN_FORM.submit == f"form:has({CONSOLE_LOGIN_FORM.password}) button[type=submit]"
