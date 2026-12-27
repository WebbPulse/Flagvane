"""Run axe-core against a console page and describe its violations without any page content.

A violation is reported by its rule, impact, help text and the CSS selectors of the elements
it found, never by their HTML, so a report can be printed in CI without echoing what a page
showed.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final

from axe_playwright_python.sync_playwright import Axe
from playwright.sync_api import Page
from pydantic import BaseModel

WCAG_TAGS: Final = ("wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa")
"""The axe rule tags every audit runs: WCAG 2.2 level A and AA."""

AXE_OPTIONS: Final[dict[str, object]] = {
    "resultTypes": ["violations"],
    "runOnly": {"type": "tag", "values": list(WCAG_TAGS)},
}
"""The options handed to `axe.run`."""

MAX_TARGETS: Final = 3
"""How many element selectors a description lists per violation."""


class _AxeNode(BaseModel):
    """One element a rule flagged, as axe reports it."""

    target: list[str | list[str]] = []


class _AxeViolation(BaseModel):
    """One failed rule, as axe reports it."""

    id: str
    impact: str | None = None
    help: str
    nodes: list[_AxeNode] = []


class _AxeResults(BaseModel):
    """The part of an `axe.run` result the audit reads."""

    violations: list[_AxeViolation] = []


@dataclass(frozen=True)
class Violation:
    """One axe rule that failed on one console page.

    Attributes:
        page: The console page's name.
        rule: The axe rule id.
        impact: How serious axe rates it, or "unknown" when axe gives no rating.
        help: The rule's one-line summary.
        targets: The CSS selector of each flagged element.
    """

    page: str
    rule: str
    impact: str
    help: str
    targets: tuple[str, ...]


def _selector(target: str | list[str]) -> str:
    """Join a target that crosses frames or shadow roots into one readable selector.

    Args:
        target: One selector, or one selector per frame or shadow root.

    Returns:
        The selector.
    """
    return target if isinstance(target, str) else " >> ".join(target)


def parse_violations(page_name: str, results: Mapping[str, object]) -> tuple[Violation, ...]:
    """Read the violations out of an `axe.run` result.

    Args:
        page_name: The console page the result belongs to.
        results: The result axe returned.

    Returns:
        One violation per failed rule, in axe's order.
    """
    parsed = _AxeResults.model_validate(results)
    return tuple(
        Violation(
            page=page_name,
            rule=violation.id,
            impact=violation.impact or "unknown",
            help=violation.help,
            targets=tuple(_selector(target) for node in violation.nodes for target in node.target),
        )
        for violation in parsed.violations
    )


def describe(violations: Sequence[Violation]) -> str:
    """Render violations as one line each, for an assertion message.

    Args:
        violations: The violations.

    Returns:
        The lines, or a sentence saying there were none.
    """
    if not violations:
        return "axe found no violations."
    lines = []
    for violation in violations:
        shown = ", ".join(violation.targets[:MAX_TARGETS])
        more = len(violation.targets) - MAX_TARGETS
        suffix = f" and {more} more" if more > 0 else ""
        lines.append(
            f"{violation.page}: {violation.rule} ({violation.impact}) {violation.help}; "
            f"{len(violation.targets)} element(s): {shown}{suffix}"
        )
    return "\n".join(lines)


def audit(page: Page, page_name: str) -> tuple[Violation, ...]:
    """Run the WCAG 2.2 AA axe rules against the page as it stands.

    Args:
        page: The page, already showing its usable content.
        page_name: The console page's name, for the report.

    Returns:
        The page's violations.
    """
    results = Axe().run(page, options=AXE_OPTIONS)
    response: Mapping[str, object] = results.response
    return parse_violations(page_name, response)
