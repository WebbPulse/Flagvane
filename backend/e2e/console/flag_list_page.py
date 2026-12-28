"""The page object of a project's flag list, where each flag is switched on or off per environment."""

from dataclasses import dataclass
from typing import Final
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import Locator, Page, Request, expect
from webbpulse.e2e.client import SAFE_METHODS

from e2e.console.flag_create_page import FlagCreatePage
from e2e.console.flag_edit_page import FlagEditPage
from e2e.console.paths import ends_with, new_flag_path, project_path

MANAGEMENT_PREFIX: Final = "/v1/"
"""The path prefix of every management API route, which the identity routes do not share."""


@dataclass(frozen=True)
class FlagListPage:
    """One project's flag list.

    Attributes:
        page: The browser page showing it.
        org_id: The org id.
        project_key: The project key.
    """

    page: Page
    org_id: str
    project_key: str

    @property
    def path(self) -> str:
        """The list's route.

        Returns:
            The path.
        """
        return project_path(self.org_id, self.project_key)

    def open(self) -> "FlagListPage":
        """Navigate to the list and wait for it to be usable.

        Returns:
            This page object.
        """
        self.page.goto(self.path, wait_until="domcontentloaded")
        return self.wait_until_ready()

    def wait_until_ready(self) -> "FlagListPage":
        """Wait for the list's own action to show.

        Returns:
            This page object.
        """
        expect(self.page.get_by_role("link", name="New flag", exact=True)).to_be_visible()
        return self

    def flag_link(self, flag_name: str) -> Locator:
        """The link opening a flag's edit page.

        Args:
            flag_name: The flag's display name.

        Returns:
            The link.
        """
        return self.page.get_by_role("link", name=flag_name, exact=True)

    def switch(self, flag_name: str, environment_name: str, *, include_hidden: bool = False) -> Locator:
        """The switch turning a flag on or off in one environment.

        Args:
            flag_name: The flag's display name.
            environment_name: The environment's display name.
            include_hidden: Whether to find the switch while an open modal dialog hides it from
                assistive technology.

        Returns:
            The switch.
        """
        return self.page.get_by_role(
            "switch", name=f"{flag_name} in {environment_name}", exact=True, include_hidden=include_hidden
        )

    def start_new_flag(self) -> FlagCreatePage:
        """Follow the new-flag link.

        Returns:
            The new-flag form, ready for input.
        """
        self.page.get_by_role("link", name="New flag", exact=True).click()
        self.page.wait_for_url(ends_with(new_flag_path(self.org_id, self.project_key)))
        return FlagCreatePage(self.page, self.org_id, self.project_key).wait_until_ready()

    def turn_on(self, flag_name: str, environment_name: str, *, production: bool) -> None:
        """Switch a flag on in one environment and wait for the console to settle on it.

        A production environment's switch changes nothing until its confirmation dialog is
        accepted, so while the dialog is open the switch must still read off and the page must
        have sent no write. The modal dialog hides the rest of the page from assistive
        technology, so the switch is looked up with hidden elements included until it closes.

        Args:
            flag_name: The flag's display name.
            environment_name: The environment's display name.
            production: Whether the console treats the environment as production.
        """
        toggle = self.switch(flag_name, environment_name)
        expect(toggle).to_be_enabled()
        expect(toggle).to_have_attribute("aria-checked", "false")
        if production:
            self._turn_on_through_dialog(flag_name, environment_name)
        else:
            toggle.click()
        expect(toggle).to_have_attribute("aria-checked", "true")
        expect(toggle).to_be_enabled()

    def _turn_on_through_dialog(self, flag_name: str, environment_name: str) -> None:
        """Click a production switch, prove nothing changed yet, and accept its confirmation dialog.

        Args:
            flag_name: The flag's display name.
            environment_name: The environment's display name.
        """
        writes: list[str] = []

        def record_write(request: Request) -> None:
            """Keep the method and path of a management API write, ignoring session refreshes.

            Args:
                request: A request the page sent.
            """
            path = urlsplit(request.url).path
            if request.method not in SAFE_METHODS and path.startswith(MANAGEMENT_PREFIX):
                writes.append(f"{request.method} {path}")

        self.page.on("request", record_write)
        try:
            self.switch(flag_name, environment_name).click()
            dialog = self.page.get_by_role("alertdialog").or_(self.page.get_by_role("dialog"))
            expect(dialog).to_contain_text(f"Turn on {flag_name} in {environment_name}?")
            behind_dialog = self.switch(flag_name, environment_name, include_hidden=True)
            expect(behind_dialog).to_have_attribute("aria-checked", "false")
        finally:
            self.page.remove_listener("request", record_write)
        if writes:
            pytest.fail(f"The console wrote before the change was confirmed: {', '.join(writes)}")
        dialog.get_by_role("button", name="Turn on", exact=True).click()
        expect(dialog).to_have_count(0)

    def open_flag(self, flag_name: str, flag_key: str) -> FlagEditPage:
        """Follow a flag's link to its edit page.

        Args:
            flag_name: The flag's display name.
            flag_key: The flag's key, which names its route.

        Returns:
            The edit page, loaded.
        """
        self.flag_link(flag_name).click()
        edit = FlagEditPage(self.page, self.org_id, self.project_key, flag_key)
        return edit.wait_until_ready()
