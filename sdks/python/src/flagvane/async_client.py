"""The asyncio client: polls the config snapshot in a task and evaluates locally."""

from __future__ import annotations

import asyncio
import contextlib
from typing import TYPE_CHECKING

from flagvane._core import (
    DEFAULT_POLL_INTERVAL,
    DEFAULT_REQUEST_TIMEOUT,
    LOGGER,
    ConfigState,
    Evaluator,
    validate_settings,
)
from flagvane.transport import AsyncTransport, ThreadedAsyncTransport

if TYPE_CHECKING:
    import logging
    from types import TracebackType

    from typing_extensions import Self


class AsyncFlagvaneClient(Evaluator):
    """Polls one environment's config snapshot from an asyncio task and evaluates flags locally.

    Polling starts with ``start`` or on entering ``async with``. Each later poll starts
    ``poll_interval`` seconds after the previous one finished, so the client never polls faster
    than configured, and polls are conditional on the held snapshot's ETag.

    Evaluation is local and synchronous, so the evaluation methods are plain methods. Until a
    snapshot loads, and whenever a flag cannot be evaluated, they return the caller's default.
    """

    def __init__(  # noqa: PLR0913
        self,
        sdk_key: str,
        *,
        base_url: str,
        poll_interval: float = DEFAULT_POLL_INTERVAL,
        request_timeout: float = DEFAULT_REQUEST_TIMEOUT,
        transport: AsyncTransport | None = None,
        logger: logging.Logger | None = None,
    ) -> None:
        """Create the client; polling starts with ``start``.

        Args:
            sdk_key: The environment's SDK key, sent as ``Authorization: Bearer``.
            base_url: The config service's base URL; the client polls ``{base_url}/v1/config``.
            poll_interval: Seconds between the end of one poll and the start of the next.
            request_timeout: Seconds to wait for each request.
            transport: How requests are sent; defaults to ``urllib`` in a worker thread.
            logger: Where connection problems and refused patterns are reported; defaults to the
                ``flagvane`` logger.

        Raises:
            ValueError: When a setting is invalid.
        """
        validate_settings(sdk_key, base_url, poll_interval, request_timeout)
        self._state = ConfigState(
            sdk_key=sdk_key,
            base_url=base_url,
            request_timeout=request_timeout,
            logger=LOGGER if logger is None else logger,
        )
        self._transport: AsyncTransport = ThreadedAsyncTransport() if transport is None else transport
        self._poll_interval = poll_interval
        self._first_poll_done = asyncio.Event()
        self._task: asyncio.Task[None] | None = None
        self._closed = False

    async def start(self) -> None:
        """Start polling in a task on the running loop. Calling it again, or after close, does nothing."""
        if self._task is None and not self._closed:
            self._task = asyncio.create_task(self._run(), name="flagvane-poller")

    async def wait_until_ready(self, timeout: float | None = None) -> bool:
        """Wait until the first poll has finished, successfully or not.

        Args:
            timeout: The most seconds to wait; ``None`` waits for the first poll however long it takes.

        Returns:
            Whether a snapshot has loaded.
        """
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(self._first_poll_done.wait(), timeout)
        return self.ready

    async def aclose(self) -> None:
        """Stop polling and wait for the task to finish. Calling it again does nothing.

        Evaluation keeps working after close, against the last snapshot loaded.
        """
        self._closed = True
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    async def __aenter__(self) -> Self:
        """Start polling on entering ``async with``.

        Returns:
            The client.
        """
        await self.start()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """Close the client.

        Args:
            exc_type: The exception type, if the block raised.
            exc_value: The exception, if the block raised.
            traceback: The traceback, if the block raised.
        """
        await self.aclose()

    async def _run(self) -> None:
        """Poll until cancelled."""
        while True:
            await self._poll()
            self._first_poll_done.set()
            await asyncio.sleep(self._poll_interval)

    async def _poll(self) -> None:
        """Fetch the snapshot once, falling back from the CDN to the config service; raises only on cancellation."""
        retry = True
        while retry:
            request = self._state.request()
            try:
                response = await self._transport.send(request)
            except Exception as error:  # noqa: BLE001
                retry = self._state.record_failure(request, error)
            else:
                retry = self._state.record_response(request, response)
