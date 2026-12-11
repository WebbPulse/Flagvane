"""End-to-end tests of the asyncio client against a local config service."""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING, Final

import pytest

from flagvane import AsyncFlagvaneClient, HttpRequest, HttpResponse
from tests.config_server import CDN_PATH, SDK_KEY, ConfigServer, example
from tests.test_client import closed_port_url, wait_for

if TYPE_CHECKING:
    from collections.abc import Iterator

FAST_POLL: Final = 0.05
WAIT: Final = 5.0


@pytest.fixture
def server() -> Iterator[ConfigServer]:
    """Serve the server-key example snapshot.

    Yields:
        The running server.
    """
    with ConfigServer() as running:
        running.publish(example("server"))
        yield running


def test_loads_polls_with_the_etag_and_evaluates(server: ConfigServer) -> None:
    """The client loads the snapshot, polls conditionally and serves typed values."""

    async def scenario() -> None:
        """Run the client until it has polled three times."""
        async with AsyncFlagvaneClient(SDK_KEY, base_url=server.base_url, poll_interval=FAST_POLL) as client:
            assert await client.wait_until_ready(WAIT)
            await asyncio.to_thread(wait_for, lambda: len(server.statuses()) >= 3)
            assert client.bool_value("new-checkout", default=False, context={"targetingKey": "user-in"})
            assert client.string_value("banner-text", "fallback") == "Welcome"

    asyncio.run(scenario())
    assert server.requests[0].headers["authorization"] == f"Bearer {SDK_KEY}"
    assert server.statuses()[:3] == [200, 304, 304]


def test_an_offline_start_returns_defaults_and_logs_once(caplog: pytest.LogCaptureFixture) -> None:
    """With the service unreachable, the client serves defaults and logs one warning."""
    caplog.set_level(logging.WARNING, logger="flagvane")

    async def scenario() -> None:
        """Run the client through several failed polls."""
        async with AsyncFlagvaneClient(SDK_KEY, base_url=closed_port_url(), poll_interval=FAST_POLL) as client:
            assert not await client.wait_until_ready(WAIT)
            await asyncio.sleep(FAST_POLL * 4)
            details = client.json_details("checkout-layout", {"columns": 1})
            assert (details.value, details.error_code) == ({"columns": 1}, "PROVIDER_NOT_READY")

    asyncio.run(scenario())
    assert len([record for record in caplog.records if record.levelno == logging.WARNING]) == 1


class _CountingTransport:
    """Answers every request with a server error and counts them."""

    def __init__(self) -> None:
        """Create the transport."""
        self.sent = 0

    async def send(self, request: HttpRequest) -> HttpResponse:
        """Count the request and fail it.

        Args:
            request: The request.

        Returns:
            A 500 response.
        """
        assert request.url == "https://config.invalid/v1/config"
        self.sent += 1
        return HttpResponse(status=500)


def test_aclose_stops_polling() -> None:
    """After aclose no further requests are sent; closing twice and starting after close do nothing."""
    transport = _CountingTransport()

    async def scenario() -> int:
        """Start, close, then wait to see whether polling continues.

        Returns:
            The number of requests sent once closed.
        """
        client = AsyncFlagvaneClient(
            SDK_KEY, base_url="https://config.invalid/", poll_interval=FAST_POLL, transport=transport
        )
        await client.start()
        await client.start()
        await client.wait_until_ready(WAIT)
        await client.aclose()
        await client.aclose()
        await client.start()
        sent = transport.sent
        await asyncio.sleep(FAST_POLL * 4)
        return sent

    sent = asyncio.run(scenario())
    assert transport.sent == sent


def test_wait_until_ready_times_out_before_start() -> None:
    """Waiting on a client that was never started returns False at the timeout."""

    async def scenario() -> bool:
        """Wait briefly on an unstarted client.

        Returns:
            What wait_until_ready returned.
        """
        client = AsyncFlagvaneClient(SDK_KEY, base_url="https://config.invalid", transport=_CountingTransport())
        return await client.wait_until_ready(0.05)

    assert asyncio.run(scenario()) is False


def test_reads_the_named_cdn_copy_and_falls_back_on_failure(server: ConfigServer) -> None:
    """The asyncio client follows the CDN URL without the key and returns to the API when the CDN fails."""
    server.cdn_path = CDN_PATH

    async def scenario() -> None:
        """Run the client through a CDN read and a CDN failure."""
        async with AsyncFlagvaneClient(SDK_KEY, base_url=server.base_url, poll_interval=FAST_POLL) as client:
            assert await client.wait_until_ready(WAIT)
            await asyncio.to_thread(wait_for, lambda: CDN_PATH in [request.path for request in server.requests])
            server.cdn_status = 404
            await asyncio.to_thread(wait_for, lambda: 404 in server.statuses())  # noqa: PLR2004
            failed = server.statuses().index(404)
            await asyncio.to_thread(wait_for, lambda: len(server.requests) > failed + 1)
            assert client.ready

    asyncio.run(scenario())
    cdn = next(request for request in server.requests if request.path == CDN_PATH)
    assert "authorization" not in cdn.headers
    failed = server.statuses().index(404)
    assert server.requests[failed + 1].path == "/v1/config"
