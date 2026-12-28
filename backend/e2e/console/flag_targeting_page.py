"""The page object of a flag's targeting page in one environment."""

from dataclasses import dataclass

from playwright.sync_api import Locator, Page, expect

from e2e.console.paths import flag_targeting_path


@dataclass(frozen=True)
class FlagTargetingPage:
    """One flag's targeting page in one environment.

    Attributes:
        page: The browser page showing it.
        org_id: The org id.
        project_key: The project key.
        flag_key: The flag key.
        environment_key: The environment key.
        environment_name: The environment's display name, which labels its switch.
    """

    page: Page
    org_id: str
    project_key: str
    flag_key: str
    environment_key: str
    environment_name: str

    def open(self) -> "FlagTargetingPage":
        """Navigate to the page and wait for the form to accept input.

        Returns:
            This page object.
        """
        path = flag_targeting_path(self.org_id, self.project_key, self.flag_key, self.environment_key)
        self.page.goto(path, wait_until="domcontentloaded")
        expect(self.page.get_by_role("button", name="Save changes")).to_be_enabled()
        expect(self.switch).to_be_enabled()
        return self

    @property
    def switch(self) -> Locator:
        """The switch turning the flag on or off in the environment.

        Returns:
            The switch.
        """
        return self.page.get_by_role("switch", name=f"On in {self.environment_name}", exact=True)

    def turn_on(self) -> None:
        """Switch the flag on in the draft."""
        self.switch.click()
        expect(self.switch).to_have_attribute("aria-checked", "true")

    def add_target(self, context_key: str, variation: str) -> None:
        """Add a target serving one context key a variation.

        Args:
            context_key: The context key.
            variation: The variation's label.
        """
        targets = self.page.get_by_role("group", name="Target ")
        position = targets.count()
        self.page.get_by_role("button", name="Add target", exact=True).click()
        target = targets.nth(position)
        target.get_by_role("textbox", name="Context keys").fill(context_key)
        target.get_by_role("combobox", name="Variation").click()
        self.page.get_by_role("option", name=variation, exact=True).click()
        expect(target.get_by_role("combobox", name="Variation")).to_contain_text(variation)

    def save(self, *, production: bool) -> None:
        """Save the draft and wait until nothing is left unsaved.

        Args:
            production: Whether the console treats the environment as production and confirms the save.
        """
        expect(self.page.get_by_text("Unsaved changes", exact=True)).to_be_visible()
        self.page.get_by_role("button", name="Save changes").click()
        if production:
            dialog = self.page.get_by_role("dialog")
            expect(dialog).to_contain_text(f"Save targeting in {self.environment_name}?")
            dialog.get_by_role("button", name="Save", exact=True).click()
            expect(dialog).to_have_count(0)
        expect(self.page.get_by_text("Targeting saved.", exact=True)).to_be_visible()
        expect(self.page.get_by_text("Unsaved changes", exact=True)).to_have_count(0)
