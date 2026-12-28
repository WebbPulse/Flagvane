"""The page object of a project's archived flags, where each one can be restored."""

from dataclasses import dataclass

from playwright.sync_api import Locator, Page, expect

from e2e.console.paths import archived_flags_path


@dataclass(frozen=True)
class ArchivedFlagsPage:
    """One project's archived flags.

    Attributes:
        page: The browser page showing them.
        org_id: The org id.
        project_key: The project key.
    """

    page: Page
    org_id: str
    project_key: str

    def open(self) -> "ArchivedFlagsPage":
        """Navigate to the page and wait for its heading.

        Returns:
            This page object.
        """
        self.page.goto(archived_flags_path(self.org_id, self.project_key), wait_until="domcontentloaded")
        expect(self.page.get_by_role("heading", name="Archived flags", exact=True)).to_be_visible()
        return self

    def restore_button(self, flag_name: str) -> Locator:
        """The button restoring a flag.

        Args:
            flag_name: The flag's display name.

        Returns:
            The button.
        """
        return self.page.get_by_role("button", name=f"Restore {flag_name}", exact=True)

    def restore(self, flag_name: str) -> None:
        """Restore a flag, and wait for the console to say so and drop it from the page.

        Args:
            flag_name: The flag's display name.
        """
        self.restore_button(flag_name).click()
        expect(self.page.get_by_text(f"{flag_name} was restored.", exact=True).first).to_be_visible()
        expect(self.restore_button(flag_name)).to_have_count(0)
