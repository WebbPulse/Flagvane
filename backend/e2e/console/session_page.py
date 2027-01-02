"""The console session as a browser test sees it: its tokens' subjects, its renewals and its page loads.

Nothing here returns or reports a token. A subject is compared, never printed.
"""

import base64
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Final

from playwright.sync_api import Page, Request, Response, Route
from pydantic import BaseModel, ConfigDict, Field
from webbpulse.e2e.identity import DEFAULT_LOGIN_PATH, DEFAULT_REFRESH_PATH

RENEWAL_POINT: Final = 0.8
"""The share of a token's life after which the console renews it."""

RENEWAL_MARGIN_SECONDS: Final = 5
"""How far past the renewal point a test moves the page's clock."""


class TokenAnswer(BaseModel):
    """The part of a login or refresh answer a journey reads.

    Attributes:
        access_token: The token, kept out of every representation.
        expires_in: Its life in seconds.
    """

    model_config = ConfigDict(hide_input_in_errors=True)

    access_token: str = Field(repr=False)
    expires_in: int

    @property
    def subject(self) -> str:
        """The account the token names, or an empty string when it names none."""
        return str(_payload(self.access_token).get("sub", ""))


def _payload(token: str) -> dict[str, object]:
    """Decode a token's claims without verifying them.

    Args:
        token: The access token.

    Returns:
        The claims.
    """
    encoded = token.split(".")[1]
    claims: dict[str, object] = json.loads(base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)))
    return claims


def without_subject(token: str) -> str:
    """Rewrite a token so it no longer names its account, which the real issuer never does.

    Args:
        token: The issued access token.

    Returns:
        The token with its subject claim removed and its old signature kept.
    """
    header, _, signature = token.split(".")
    claims = {name: value for name, value in _payload(token).items() if name != "sub"}
    encoded = base64.urlsafe_b64encode(json.dumps(claims).encode()).rstrip(b"=").decode()
    return f"{header}.{encoded}.{signature}"


def is_token_path(path: str) -> Callable[[str], bool]:
    """Match the URLs of one identity route.

    Args:
        path: The route's path.

    Returns:
        A predicate over URLs.
    """
    return lambda url: url.split("?", maxsplit=1)[0].endswith(path)


@dataclass
class SessionPage:
    """A console page, with a count of its loads and the tokens its API requests carried.

    Attributes:
        page: The browser page.
        loads: How many documents the page has loaded since the last `restart_count`.
        bearers: The authorization of each API read since the last `restart_count`, never reported.
    """

    page: Page
    loads: int = 0
    bearers: list[str] = field(default_factory=list, repr=False)

    def __post_init__(self) -> None:
        """Start counting loads and watching requests."""
        self.page.on("domcontentloaded", self._count_load)
        self.page.on("request", self._note_bearer)

    def _count_load(self, page: Page) -> None:
        """Count a document the page loaded; a route change inside the console loads none.

        Args:
            page: The page.
        """
        del page
        self.loads += 1

    def _note_bearer(self, request: Request) -> None:
        """Remember what an API request was authorized with.

        Args:
            request: The request.
        """
        if (authorization := request.headers.get("authorization")) is not None:
            self.bearers.append(authorization)

    def restart_count(self) -> None:
        """Forget the loads and requests seen so far."""
        self.loads = 0
        self.bearers.clear()

    def answer_to(self, path: str, act: Callable[[], object]) -> TokenAnswer:
        """Do something in the page and read the token answer it leads to.

        Args:
            path: The login or refresh route expected to answer.
            act: What to do in the page.

        Returns:
            The answer.
        """
        matches = is_token_path(path)

        def is_answer(response: Response) -> bool:
            return response.request.method == "POST" and matches(response.url)

        with self.page.expect_response(is_answer) as answered:
            act()
        return TokenAnswer.model_validate(answered.value.json())

    def sign_in(self, submit: Callable[[], object]) -> TokenAnswer:
        """Sign in and read the login's answer.

        Args:
            submit: Completes the sign-in form.

        Returns:
            The answer.
        """
        return self.answer_to(DEFAULT_LOGIN_PATH, submit)

    def reload(self) -> TokenAnswer:
        """Load the page again and read the refresh that restores its session.

        Returns:
            The answer.
        """
        return self.answer_to(DEFAULT_REFRESH_PATH, lambda: self.page.reload(wait_until="domcontentloaded"))

    def pass_renewal_point(self, current: TokenAnswer) -> None:
        """Move the page's clock past the moment its token is renewed.

        Args:
            current: The token the page holds.
        """
        seconds = int(current.expires_in * RENEWAL_POINT) + RENEWAL_MARGIN_SECONDS
        self.page.clock.fast_forward(seconds * 1000)

    def renew(self, current: TokenAnswer) -> TokenAnswer:
        """Let the page's own timer renew its token.

        Args:
            current: The token the page holds.

        Returns:
            The renewal's answer.
        """
        return self.answer_to(DEFAULT_REFRESH_PATH, lambda: self.pass_renewal_point(current))

    def refuse_tokens_from(self, path: str) -> None:
        """Have one route's real answers reach the page with their subject removed.

        Args:
            path: The login or refresh route.
        """

        def strip(route: Route) -> None:
            if route.request.method != "POST":
                route.fallback()
                return
            response = route.fetch()
            body: dict[str, object] = response.json()
            body["access_token"] = without_subject(str(body["access_token"]))
            route.fulfill(response=response, json=body)

        self.page.route(is_token_path(path), strip)
