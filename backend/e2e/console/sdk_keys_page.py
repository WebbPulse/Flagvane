"""The page object of a project's SDK keys, where keys are created and revoked."""

from dataclasses import dataclass

from playwright.sync_api import Locator, Page, expect
from pydantic import SecretStr

from e2e.console.failure_capture import NEW_SDK_KEY_SELECTOR
from e2e.console.paths import sdk_keys_path


@dataclass(frozen=True)
class SdkKeysPage:
    """One project's SDK keys, showing its first environment.

    Attributes:
        page: The browser page showing them.
        org_id: The org id.
        project_key: The project key.
    """

    page: Page
    org_id: str
    project_key: str

    def open(self) -> "SdkKeysPage":
        """Navigate to the page and wait for its heading.

        Returns:
            This page object.
        """
        self.page.goto(sdk_keys_path(self.org_id, self.project_key), wait_until="domcontentloaded")
        expect(self.page.get_by_role("heading", name="SDK keys", exact=True)).to_be_visible()
        return self

    def row(self, name: str) -> Locator:
        """The row of a key.

        Args:
            name: The key's name.

        Returns:
            The row.
        """
        return self.page.get_by_role("row").filter(has_text=name)

    def create_server_key(self, name: str) -> SecretStr:
        """Create a server key in the shown environment, take its secret and leave the dialog.

        Args:
            name: The key's name.

        Returns:
            The secret, wrapped so no failure report prints it.
        """
        self.page.get_by_role("button", name="New SDK key", exact=True).click()
        form = self.page.get_by_role("dialog", name="New SDK key")
        form.locator('input[name="name"]').fill(name)
        form.get_by_role("button", name="Create key", exact=True).click()
        shown = self.page.get_by_role("dialog", name=f"{name} was created")
        secret = SecretStr(shown.locator(NEW_SDK_KEY_SELECTOR).inner_text().strip())
        shown.get_by_role("button", name="Done", exact=True).click()
        expect(shown).to_have_count(0)
        expect(self.row(name)).to_contain_text("Active")
        return secret

    def revoke(self, name: str) -> None:
        """Revoke a key, and wait for the page to list it as revoked.

        Args:
            name: The key's name.
        """
        self.row(name).get_by_role("button").click()
        dialog = self.page.get_by_role("dialog", name=f"Revoke {name}?")
        dialog.get_by_role("button", name="Revoke", exact=True).click()
        expect(dialog).to_have_count(0)
        expect(self.row(name)).to_contain_text("Revoked")
