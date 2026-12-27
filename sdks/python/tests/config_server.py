"""A local config service on the standard library's HTTP server, for exercising the clients end to end."""

from __future__ import annotations

import gzip
import hashlib
import json
import threading
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from types import TracebackType

    from typing_extensions import Self

    from flagvane import JSONValue

EXAMPLES: Final = Path(__file__).resolve().parents[3] / "spec" / "snapshot" / "examples"
SDK_KEY: Final = "flagvane_srv_test-key"


def example(name: str) -> dict[str, JSONValue]:
    """Load an example snapshot from ``spec/snapshot/examples``.

    Args:
        name: The file stem, such as ``server``.

    Returns:
        The decoded document.

    Raises:
        TypeError: When the file does not hold a JSON object.
    """
    document: object = json.loads((EXAMPLES / f"{name}.json").read_text(encoding="utf-8"))
    if not isinstance(document, dict):
        message = f"{name}.json is not a JSON object"
        raise TypeError(message)
    return {str(key): value for key, value in document.items()}


REFUSAL: Final = 'matches pattern "(a+)+" is outside the portable dialect or too slow to search'


def refusing_snapshot() -> dict[str, JSONValue]:
    """Build a snapshot whose ``banner-text`` flag holds a ``matches`` pattern the SDK refuses.

    Returns:
        The snapshot document.
    """
    document = example("server")
    flags = document["flags"]
    assert isinstance(flags, dict)
    flag = flags["banner-text"]
    assert isinstance(flag, dict)
    clause: JSONValue = {"attribute": "email", "op": "matches", "values": ["(a+)+"]}
    flag["rules"] = [{"id": "slow", "clauses": [clause], "variation": 1}]
    return document


@dataclass(frozen=True)
class RecordedRequest:
    """A request the server received.

    Attributes:
        path: The request path.
        headers: The request headers with lower-case names.
        status: The status the server answered with.
    """

    path: str
    headers: dict[str, str]
    status: int


CDN_PATH: Final = "/snapshots/v1/org/web/production/server/token/latest.json"


class ConfigServer:
    """Serves one snapshot at ``/v1/config`` with a content-addressed ETag and ``304`` on match.

    With ``cdn_path`` set, the config response names that path in ``Flagvane-Snapshot-URL``
    and the path serves the same snapshot under its own ETag, as CloudFront does, answering
    ``cdn_status`` instead when that is set. ``cdn_base`` points the named URL at another host.
    """

    def __init__(self) -> None:
        """Create the server on a free local port; it serves nothing until ``publish``."""
        self.requests: list[RecordedRequest] = []
        self.forced_status: int | None = None
        self.cdn_path: str | None = None
        self.cdn_base: str | None = None
        self.cdn_status: int | None = None
        self.gzip = False
        self._body: bytes | None = None
        self._etag: str | None = None
        self._lock = threading.Lock()
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    @property
    def base_url(self) -> str:
        """The server's base URL."""
        host, port = self._server.server_address[:2]
        return f"http://{host!s}:{port}"

    def publish(self, document: dict[str, JSONValue] | bytes) -> None:
        """Serve a new snapshot.

        Args:
            document: The snapshot, or raw bytes to serve as the body.
        """
        body = document if isinstance(document, bytes) else json.dumps(document).encode()
        with self._lock:
            self._body = body
            self._etag = f'"{hashlib.sha256(body).hexdigest()}"'

    def statuses(self) -> list[int]:
        """List the statuses answered so far.

        Returns:
            The statuses in request order.
        """
        with self._lock:
            return [request.status for request in self.requests]

    def __enter__(self) -> Self:
        """Start serving.

        Returns:
            The server.
        """
        self._thread.start()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """Stop serving.

        Args:
            exc_type: The exception type, if the block raised.
            exc_value: The exception, if the block raised.
            traceback: The traceback, if the block raised.
        """
        self._server.shutdown()
        self._server.server_close()

    def _answer(self, path: str, headers: dict[str, str]) -> tuple[int, dict[str, str], bytes]:
        """Decide the response to a request and record it.

        Args:
            path: The request path.
            headers: The request headers with lower-case names.

        Returns:
            The status, response headers and body.
        """
        with self._lock:
            if self.cdn_path is not None and path == self.cdn_path:
                return self._answer_cdn(path, headers)
            status, response_headers, body = self.forced_status or 200, {}, b""
            if self.cdn_path is not None and status in {200, 304}:
                response_headers["Flagvane-Snapshot-URL"] = f"{self.cdn_base or self.base_url}{self.cdn_path}"
            if self.forced_status is None and (path != "/v1/config" or self._body is None):
                status = 404
            elif self.forced_status is None and self._etag is not None:
                response_headers["ETag"] = self._etag
                if headers.get("if-none-match") == self._etag:
                    status = 304
                elif self._body is not None:
                    body = gzip.compress(self._body) if self.gzip else self._body
                    response_headers["Content-Type"] = "application/json"
                    if self.gzip:
                        response_headers["Content-Encoding"] = "gzip"
            self.requests.append(RecordedRequest(path=path, headers=headers, status=status))
        return status, response_headers, body

    def _answer_cdn(self, path: str, headers: dict[str, str]) -> tuple[int, dict[str, str], bytes]:
        """Answer a CDN read and record it; the caller holds the lock.

        Args:
            path: The request path.
            headers: The request headers with lower-case names.

        Returns:
            The status, response headers and body.
        """
        status, response_headers, body = self.cdn_status or 200, {}, b""
        if self.cdn_status is None and self._body is not None:
            etag = f'"cdn-{hashlib.md5(self._body, usedforsecurity=False).hexdigest()}"'
            response_headers["ETag"] = etag
            if headers.get("if-none-match") == etag:
                status = 304
            else:
                body = self._body
                response_headers["Content-Type"] = "application/json"
        self.requests.append(RecordedRequest(path=path, headers=headers, status=status))
        return status, response_headers, body

    def _handler(self) -> type[BaseHTTPRequestHandler]:
        """Build the request handler class bound to this server.

        Returns:
            The handler class.
        """
        answer = self._answer

        class Handler(BaseHTTPRequestHandler):
            """Answers GET requests through the enclosing server."""

            def do_GET(self) -> None:
                """Answer a GET request."""
                headers = {name.lower(): value for name, value in self.headers.items()}
                status, response_headers, body = answer(self.path, headers)
                self.send_response(status)
                for name, value in response_headers.items():
                    self.send_header(name, value)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format: str, *args: object) -> None:  # noqa: A002
                """Keep test output quiet.

                Args:
                    format: The message format.
                    *args: The format arguments.
                """

        return Handler
