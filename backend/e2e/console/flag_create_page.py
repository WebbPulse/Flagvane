"""The page object of the form creating a flag."""

from dataclasses import dataclass

from playwright.sync_api import Page, expect

from e2e.console.paths import ends_with, project_path


@dataclass(frozen=True)
class FlagCreatePage:
    """The new-flag form of one project.

    Attributes:
        page: The browser page showing it.
        org_id: The org id.
        project_key: The project key.
    """

    page: Page
    org_id: str
    project_key: str

    def wait_until_ready(self) -> "FlagCreatePage":
        """Wait for the form to accept input.

        Returns:
            This page object.
        """
        expect(self.page.get_by_label("Key", exact=True)).to_be_editable()
        expect(self.page.get_by_role("button", name="Create flag")).to_be_enabled()
        return self

    def create_boolean_flag(self, key: str, name: str) -> None:
        """Fill in the key and name, submit, and wait to be sent back to the flag list.

        Args:
            key: The new flag's key.
            name: The new flag's name.
        """
        self.page.get_by_label("Key", exact=True).fill(key)
        self.page.get_by_label("Name", exact=True).fill(name)
        self.page.get_by_role("button", name="Create flag").click()
        self.page.wait_for_url(ends_with(project_path(self.org_id, self.project_key)))
