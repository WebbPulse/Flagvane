"""The page object of a flag's edit page."""

from dataclasses import dataclass

from playwright.sync_api import Page, expect

from e2e.console.paths import ends_with, project_path


@dataclass(frozen=True)
class FlagEditPage:
    """One flag's edit page.

    Attributes:
        page: The browser page showing it.
        org_id: The org id.
        project_key: The project key.
        flag_key: The flag key.
    """

    page: Page
    org_id: str
    project_key: str
    flag_key: str

    def wait_until_ready(self) -> "FlagEditPage":
        """Wait for the flag to load into the form.

        Returns:
            This page object.
        """
        expect(self.page.get_by_role("button", name="Save changes")).to_be_enabled()
        return self

    def archive(self) -> None:
        """Archive the flag, accept the confirmation and wait to be sent back to the flag list."""
        self.page.get_by_role("button", name="Archive flag").click()
        dialog = self.page.get_by_role("dialog")
        expect(dialog).to_contain_text(f"Archive {self.flag_key}?")
        dialog.get_by_role("button", name="Archive", exact=True).click()
        self.page.wait_for_url(ends_with(project_path(self.org_id, self.project_key)))
