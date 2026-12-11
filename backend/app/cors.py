"""Per-route CORS: SDK routes answer any origin, every other route only the console's.

An HTTP API's own CORS configuration covers the whole API, so it cannot open the SDK routes to
customer sites while keeping the management API locked to the console. The application answers
CORS itself instead, choosing the policy by path.
"""

from collections.abc import Sequence
from typing import Final

from starlette.middleware.cors import CORSMiddleware
from starlette.types import ASGIApp, Receive, Scope, Send
from webbpulse.http import DEFAULT_CORS_ALLOW_HEADERS, REQUEST_ID_HEADER

from app.sdk_routes import SNAPSHOT_URL_HEADER

SDK_CORS_PATHS: Final = frozenset({"/v1/config", "/v1/evaluate"})
"""The routes browser SDKs call with an SDK key from a customer's origin."""

SDK_CORS_ALLOW_HEADERS: Final = ("Authorization", "Content-Type", "If-None-Match")
"""The request headers a browser SDK sends: its key, a JSON body and its held ETag."""

SDK_CORS_EXPOSE_HEADERS: Final = ("ETag", SNAPSHOT_URL_HEADER)
"""The response headers a browser SDK reads to poll conditionally and move to the CDN copy."""

CONSOLE_CORS_EXPOSE_HEADERS: Final = (
    REQUEST_ID_HEADER,
    "ETag",
    "RateLimit",
    "RateLimit-Policy",
    "Retry-After",
    "X-RateLimit-Limit",
    "X-RateLimit-Remaining",
    "X-RateLimit-Reset",
)
"""The response headers the console reads, the same set the shared service CORS exposes."""

CORS_MAX_AGE: Final = 86400
"""Seconds a browser may cache a preflight answer."""


class RouteCorsMiddleware:
    """Answer CORS for SDK routes from any origin and for every other route from the console only.

    SDK routes authenticate with an SDK key in ``Authorization``, never a cookie, so they allow
    every origin without credentials. Every other route keeps the console's policy: its exact
    origins, with credentials.

    Attributes:
        app: The console policy's middleware, wrapping the downstream application. It is the
            ``app`` attribute so the shared error middleware, which walks that chain for a
            ``CORSMiddleware``, still adds the console's CORS headers to a 500 it renders.
    """

    def __init__(self, app: ASGIApp, *, console_origins: Sequence[str]) -> None:
        """Build both policies around the downstream application.

        Args:
            app: The downstream application.
            console_origins: The console's exact origins. Empty allows no origin on the
                console routes.
        """
        self.app: CORSMiddleware = CORSMiddleware(
            app,
            allow_origins=list(console_origins),
            allow_credentials=True,
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
            allow_headers=list(DEFAULT_CORS_ALLOW_HEADERS),
            expose_headers=list(CONSOLE_CORS_EXPOSE_HEADERS),
            max_age=CORS_MAX_AGE,
        )
        self._sdk: CORSMiddleware = CORSMiddleware(
            app,
            allow_origins=["*"],
            allow_credentials=False,
            allow_methods=["GET", "POST", "OPTIONS"],
            allow_headers=list(SDK_CORS_ALLOW_HEADERS),
            expose_headers=list(SDK_CORS_EXPOSE_HEADERS),
            max_age=CORS_MAX_AGE,
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Route the request through the policy its path calls for.

        Args:
            scope: The ASGI connection scope.
            receive: The ASGI receive channel.
            send: The ASGI send channel.
        """
        if scope["type"] == "http" and scope["path"] in SDK_CORS_PATHS:
            await self._sdk(scope, receive, send)
            return
        await self.app(scope, receive, send)
