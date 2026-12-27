"""The console journeys read axe results into violations and describe them without page content."""

from e2e.console.accessibility import Violation, describe, parse_violations
from e2e.console.paths import ends_with, flag_path, flag_targeting_path, new_flag_path, project_path


def test_each_failed_rule_becomes_one_violation_with_every_flagged_selector() -> None:
    """A rule's nodes flatten into selectors, and a frame-crossing target joins into one."""
    results = {
        "violations": [
            {
                "id": "color-contrast",
                "impact": "serious",
                "help": "Elements must meet minimum color contrast ratio thresholds",
                "nodes": [
                    {"target": ["header .fv-brand"], "html": "<h1>secret text</h1>"},
                    {"target": [["iframe#billing", "button.pay"]]},
                ],
            },
            {"id": "label", "help": "Form elements must have labels", "nodes": []},
        ],
        "passes": [{"id": "ignored"}],
    }

    violations = parse_violations("flag_list", results)

    assert violations == (
        Violation(
            page="flag_list",
            rule="color-contrast",
            impact="serious",
            help="Elements must meet minimum color contrast ratio thresholds",
            targets=("header .fv-brand", "iframe#billing >> button.pay"),
        ),
        Violation(page="flag_list", rule="label", impact="unknown", help="Form elements must have labels", targets=()),
    )


def test_a_result_without_violations_parses_to_none() -> None:
    """A clean page reports nothing."""
    assert parse_violations("sign_in", {"violations": []}) == ()
    assert parse_violations("sign_in", {}) == ()


def test_the_description_names_page_rule_and_selectors_but_caps_the_list() -> None:
    """Each violation is one line; past three selectors the rest are counted, and no HTML is shown."""
    violation = Violation(
        page="flag_edit",
        rule="button-name",
        impact="critical",
        help="Buttons must have discernible text",
        targets=("#a", "#b", "#c", "#d", "#e"),
    )

    text = describe([violation])

    assert text == (
        "flag_edit: button-name (critical) Buttons must have discernible text; 5 element(s): #a, #b, #c and 2 more"
    )
    assert describe([]) == "axe found no violations."


def test_paths_match_the_console_routes_and_the_url_pattern_pins_the_whole_path() -> None:
    """Routes encode their keys, and the URL pattern matches only that exact path on any origin."""
    assert project_path("org 1", "web") == "/orgs/org%201/projects/web"
    assert new_flag_path("o", "web") == "/orgs/o/projects/web/flags/new"
    assert flag_path("o", "web", "a/b") == "/orgs/o/projects/web/flags/a%2Fb"
    assert flag_targeting_path("o", "web", "a", "b/c") == "/orgs/o/projects/web/flags/a/environments/b%2Fc"

    pattern = ends_with(project_path("o", "web"))

    assert pattern.match("https://staging.flagvane.dev/orgs/o/projects/web")
    assert pattern.match("http://127.0.0.1:5173/orgs/o/projects/web/")
    assert not pattern.match("https://staging.flagvane.dev/orgs/o/projects/web/flags/new")
