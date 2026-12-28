"""The page object of a project's environments, where they are created, archived and restored."""

from dataclasses import dataclass

from playwright.sync_api import Locator, Page, expect

from e2e.console.paths import environments_path


@dataclass(frozen=True)
class EnvironmentsPage:
    """One project's environments.

    Attributes:
        page: The browser page showing them.
        org_id: The org id.
        project_key: The project key.
    """

    page: Page
    org_id: str
    project_key: str

    def open(self) -> "EnvironmentsPage":
        """Navigate to the page and wait for its heading.

        Returns:
            This page object.
        """
        self.page.goto(environments_path(self.org_id, self.project_key), wait_until="domcontentloaded")
        expect(self.page.get_by_role("heading", name="Environments", exact=True)).to_be_visible()
        return self

    def archive_button(self, name: str) -> Locator:
        """The button archiving a live environment.

        Args:
            name: The environment's display name.

        Returns:
            The button.
        """
        return self.page.get_by_role("button", name=f"Archive {name}", exact=True)

    def restore_button(self, name: str) -> Locator:
        """The button restoring an archived environment.

        Args:
            name: The environment's display name.

        Returns:
            The button.
        """
        return self.page.get_by_role("button", name=f"Restore {name}", exact=True)

    def create(self, name: str, key: str) -> None:
        """Create an environment, and wait for the page to list it.

        Args:
            name: The environment's display name.
            key: The environment's key.
        """
        self.page.get_by_role("button", name="New environment", exact=True).click()
        dialog = self.page.get_by_role("dialog", name="New environment")
        dialog.locator('input[name="name"]').fill(name)
        dialog.locator('input[name="key"]').fill(key)
        dialog.get_by_role("button", name="Create environment", exact=True).click()
        expect(dialog).to_have_count(0)
        expect(self.archive_button(name)).to_be_visible()

    def archive(self, name: str) -> None:
        """Archive an environment, and wait for the page to drop it from the live ones.

        Args:
            name: The environment's display name.
        """
        self.archive_button(name).click()
        dialog = self.page.get_by_role("dialog", name=f"Archive {name}?")
        dialog.get_by_role("button", name="Archive", exact=True).click()
        expect(dialog).to_have_count(0)
        expect(self.archive_button(name)).to_have_count(0)

    def show_archived(self) -> None:
        """List the archived environments too."""
        self.page.get_by_role("switch", name="Show archived", exact=True).click()
