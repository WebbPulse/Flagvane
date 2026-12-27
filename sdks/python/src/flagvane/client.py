"""The thread-based client: polls the config snapshot in a background thread and evaluates locally."""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING

from flagvane._core import (
    DEFAULT_POLL_INTERVAL,
    DEFAULT_REQUEST_TIMEOUT,
    LOGGER,
    ConfigState,
    Evaluator,
    validate_settings,
)
from flagvane.transport import Transport, UrllibTransport

if TYPE_CHECKING:
    import logging
    from types import TracebackType

    from typing_extensions import Self


class FlagvaneClient(Evaluator):
    """Polls one environment's config snapshot from a daemon thread and evaluates flags locally.

    The first poll starts as soon as the client is created. Each later poll starts
    ``poll_interval`` seconds after the previous one finished, whether it succeeded or failed,
    so the client never polls faster than configured. Polls are conditional on the held
    snapshot's ETag, so an unchanged config costs a ``304`` with no body.

    Until a snapshot loads, and whenever a flag cannot be evaluated, the evaluation methods
    return the caller's default. When the service is unreachable the client keeps serving the
    last snapshot it loaded and logs one warning per outage.
    """

    def __init__(  # noqa: PLR0913
        self,
        sdk_key: str,
        *,
        base_url: str,
        poll_interval: float = DEFAULT_POLL_INTERVAL,
        request_timeout: float = DEFAULT_REQUEST_TIMEOUT,
        transport: Transport | None = None,
        logger: logging.Logger | None = None,
    ) -> None:
        """Create the client and start polling.

        Args:
            sdk_key: The environment's SDK key, sent as ``Authorization: Bearer``.
            base_url: The config service's base URL; the client polls ``{base_url}/v1/config``.
            poll_interval: Seconds between the end of one poll and the start of the next.
            request_timeout: Seconds to wait for each request.
            transport: How requests are sent; defaults to ``UrllibTransport``.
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
        self._transport: Transport = UrllibTransport() if transport is None else transport
        self._poll_interval = poll_interval
        self._stopped = threading.Event()
        self._first_poll_done = threading.Event()
        self._thread = threading.Thread(target=self._run, name="flagvane-poller", daemon=True)
        self._thread.start()

    def wait_until_ready(self, timeout: float | None = None) -> bool:
        """Block until the first poll has finished, successfully or not.

        Args:
            timeout: The most seconds to wait; ``None`` waits for the first poll however long it takes.

        Returns:
            Whether a snapshot has loaded.
        """
        self._first_poll_done.wait(timeout)
        return self.ready

    def close(self, timeout: float | None = None) -> None:
        """Stop polling and wait for the poller thread to exit. Calling it again does nothing.

        Evaluation keeps working after close, against the last snapshot loaded.

        Args:
            timeout: The most seconds to wait for an in-flight poll to finish.
        """
        self._stopped.set()
        if self._thread is not threading.current_thread():
            self._thread.join(timeout)

    def __enter__(self) -> Self:
        """Use the client as a context manager that closes it on exit.

        Returns:
            The client.
        """
        return self

    def __exit__(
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
        self.close()

    def _run(self) -> None:
        """Poll until closed."""
        while not self._stopped.is_set():
            self._poll()
            self._first_poll_done.set()
            self._stopped.wait(self._poll_interval)

    def _poll(self) -> None:
        """Fetch the snapshot once, falling back from the CDN to the config service; never raises."""
        retry = True
        while retry:
            request = self._state.request()
            try:
                response = self._transport.send(request)
            except Exception as error:  # noqa: BLE001
                retry = self._state.record_failure(request, error)
            else:
                retry = self._state.record_response(request, response)
