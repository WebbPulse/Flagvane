"""HTTP transports: the standard-library default and the protocols a custom transport implements."""

from __future__ import annotations

import asyncio
import gzip
import urllib.error
import urllib.request
import zlib
from dataclasses import dataclass, field
from http.client import HTTPException
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from collections.abc import Mapping
    from email.message import Message


class TransportError(Exception):
    """Raised by a transport when no HTTP response was received."""


@dataclass(frozen=True)
class HttpRequest:
    """A GET request for the config snapshot.

    Attributes:
        url: The absolute URL.
        headers: Request headers.
        timeout: Seconds to wait for the connection and for each read.
    """

    url: str
    headers: Mapping[str, str]
    timeout: float


@dataclass(frozen=True)
class HttpResponse:
    """A received HTTP response, whatever its status.

    Attributes:
        status: The HTTP status code.
        headers: Response headers with lower-case names.
        body: The decoded body, with any content encoding removed.
    """

    status: int
    headers: Mapping[str, str] = field(default_factory=dict)
    body: bytes = b""


class Transport(Protocol):
    """Sends a request and blocks until the response arrives."""

    def send(self, request: HttpRequest) -> HttpResponse:
        """Send a request.

        Args:
            request: The request.

        Returns:
            The response, for every status code.

        Raises:
            TransportError: When no response was received.
        """
        ...


class AsyncTransport(Protocol):
    """Sends a request without blocking the event loop."""

    async def send(self, request: HttpRequest) -> HttpResponse:
        """Send a request.

        Args:
            request: The request.

        Returns:
            The response, for every status code.

        Raises:
            TransportError: When no response was received.
        """
        ...


def _decode(body: bytes, headers: Mapping[str, str]) -> bytes:
    """Remove a gzip or deflate content encoding.

    Args:
        body: The raw body.
        headers: The response headers with lower-case names.

    Returns:
        The decoded body.

    Raises:
        TransportError: When the body does not match its declared encoding.
    """
    encoding = headers.get("content-encoding", "identity").strip().lower()
    try:
        if encoding == "gzip":
            return gzip.decompress(body)
        if encoding == "deflate":
            return zlib.decompress(body)
    except (OSError, EOFError, zlib.error) as error:
        message = f"response body is not valid {encoding}"
        raise TransportError(message) from error
    return body


def _lower(headers: Message) -> dict[str, str]:
    """Copy response headers with lower-case names.

    Args:
        headers: The headers as ``urllib`` returns them.

    Returns:
        The headers keyed by lower-case name.
    """
    return {name.lower(): value for name, value in headers.items()}


class UrllibTransport:
    """The default transport, built on ``urllib.request`` with gzip support."""

    def send(self, request: HttpRequest) -> HttpResponse:
        """Send a GET request.

        Args:
            request: The request.

        Returns:
            The response, including non-2xx statuses such as ``304`` and ``401``.

        Raises:
            TransportError: When the connection fails, times out, or the body cannot be read.
        """
        if not request.url.startswith(("https://", "http://")):
            message = f"unsupported URL scheme in {request.url!r}"
            raise TransportError(message)
        outgoing = urllib.request.Request(  # noqa: S310
            request.url, headers={**request.headers, "Accept-Encoding": "gzip"}, method="GET"
        )
        try:
            with urllib.request.urlopen(outgoing, timeout=request.timeout) as response:  # noqa: S310
                headers = _lower(response.headers)
                return HttpResponse(status=response.status, headers=headers, body=_decode(response.read(), headers))
        except urllib.error.HTTPError as error:
            with error:
                headers = _lower(error.headers)
                return HttpResponse(status=error.code, headers=headers, body=_decode(error.read(), headers))
        except (OSError, HTTPException) as error:
            raise TransportError(str(error) or type(error).__name__) from error


class ThreadedAsyncTransport:
    """Runs a blocking transport in a worker thread, so the standard library serves asyncio callers."""

    def __init__(self, transport: Transport | None = None) -> None:
        """Create the transport.

        Args:
            transport: The blocking transport to run; defaults to ``UrllibTransport``.
        """
        self._transport: Transport = UrllibTransport() if transport is None else transport

    async def send(self, request: HttpRequest) -> HttpResponse:
        """Send a request from a worker thread.

        Args:
            request: The request.

        Returns:
            The response, for every status code.
        """
        return await asyncio.to_thread(self._transport.send, request)
