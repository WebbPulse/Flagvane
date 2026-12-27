"""End-to-end tests of the thread-based client against a local config service."""

from __future__ import annotations

import logging
import socket
import threading
import time
from typing import TYPE_CHECKING, Final

import pytest

from flagvane import EvaluationDetails, FlagvaneClient, HttpRequest, HttpResponse
from tests.config_server import CDN_PATH, REFUSAL, SDK_KEY, ConfigServer, example, refusing_snapshot

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from flagvane import EvaluationContext

FAST_POLL: Final = 0.05
WAIT: Final = 5.0


def wait_for(condition: Callable[[], bool], timeout: float = WAIT) -> None:
    """Wait until a condition holds.

    Args:
        condition: The condition to poll.
        timeout: The most seconds to wait.

    Raises:
        AssertionError: When the condition still fails at the deadline.
    """
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            message = "condition not met in time"
            raise AssertionError(message)
        time.sleep(0.01)


def closed_port_url() -> str:
    """Find a local URL nothing listens on, so connections are refused at once.

    Returns:
        The base URL.
    """
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    return f"http://127.0.0.1:{port}"


@pytest.fixture
def server() -> Iterator[ConfigServer]:
    """Serve the server-key example snapshot.

    Yields:
        The running server.
    """
    with ConfigServer() as running:
        running.publish(example("server"))
        yield running


def test_evaluates_every_flag_type_from_the_served_snapshot(server: ConfigServer) -> None:
    """Once loaded, the typed methods serve the snapshot's variations."""
    with FlagvaneClient(SDK_KEY, base_url=server.base_url) as client:
        assert client.wait_until_ready(WAIT)
        beta_user: EvaluationContext = {"targetingKey": "user-in"}
        big_org: EvaluationContext = {"kind": "org", "targetingKey": "o", "attributes": {"seats": 500}}
        assert client.bool_value("new-checkout", default=False, context=beta_user) is True
        assert client.string_value("banner-text", "fallback", {"targetingKey": "user-vip"}) == "Welcome back, VIP"
        assert client.number_value("max-items", 0, big_org) == 25.5
        assert client.json_value("checkout-layout", None, beta_user) == {"columns": 2, "theme": "dark"}
        assert client.config_version == 42


def test_details_report_the_reason_rule_and_variation(server: ConfigServer) -> None:
    """Details carry the engine's reason, rule id and variation index."""
    with FlagvaneClient(SDK_KEY, base_url=server.base_url) as client:
        client.wait_until_ready(WAIT)
        details = client.bool_details("new-checkout", default=False, context={"targetingKey": "user-in"})
    assert details == EvaluationDetails(
        "new-checkout", value=True, variation_index=1, reason="TARGETING_MATCH", rule_id="beta-users"
    )


def test_sends_the_sdk_key_and_polls_conditionally_on_the_etag(server: ConfigServer) -> None:
    """Every poll carries the bearer key; polls after the first send If-None-Match and get 304."""
    with FlagvaneClient(SDK_KEY, base_url=server.base_url, poll_interval=FAST_POLL) as client:
        wait_for(lambda: len(server.statuses()) >= 3)
        assert client.bool_value("new-checkout", default=False, context={"targetingKey": "user-in"})
    first, second = server.requests[0], server.requests[1]
    assert first.path == "/v1/config"
    assert first.headers["authorization"] == f"Bearer {SDK_KEY}"
    assert "if-none-match" not in first.headers
    assert first.status == 200
    assert second.headers["if-none-match"].startswith('"')
    assert second.status == 304


def test_picks_up_a_newly_published_snapshot(server: ConfigServer) -> None:
    """A change on the server reaches the client on its next poll."""
    with FlagvaneClient(SDK_KEY, base_url=server.base_url, poll_interval=FAST_POLL) as client:
        client.wait_until_ready(WAIT)
        updated = example("server")
        updated["version"] = 43
        server.publish(updated)
        wait_for(lambda: client.config_version == 43)


def test_decodes_a_gzip_encoded_snapshot(server: ConfigServer) -> None:
    """A gzip content encoding is removed before parsing."""
    server.gzip = True
    with FlagvaneClient(SDK_KEY, base_url=server.base_url) as client:
        assert client.wait_until_ready(WAIT)


def test_an_offline_start_returns_defaults_and_logs_once(caplog: pytest.LogCaptureFixture) -> None:
    """With the service unreachable, every method returns its default and one warning is logged."""
    caplog.set_level(logging.DEBUG, logger="flagvane")
    with FlagvaneClient(SDK_KEY, base_url=closed_port_url(), poll_interval=FAST_POLL) as client:
        assert not client.wait_until_ready(WAIT)
        wait_for(lambda: sum(record.name == "flagvane" for record in caplog.records) >= 3)
        assert client.bool_value("new-checkout", default=True) is True
        assert client.string_value("banner-text", "fallback") == "fallback"
        assert client.number_value("max-items", 7) == 7
        assert client.json_value("checkout-layout", {"columns": 0}) == {"columns": 0}
        details = client.bool_details("new-checkout", default=False)
    assert details.reason == "ERROR"
    assert details.error_code == "PROVIDER_NOT_READY"
    warnings = [record for record in caplog.records if record.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert "serving defaults" in warnings[0].getMessage()


def test_keeps_serving_the_last_snapshot_through_an_outage(
    server: ConfigServer, caplog: pytest.LogCaptureFixture
) -> None:
    """Server errors keep the loaded snapshot, log one warning, and log recovery."""
    caplog.set_level(logging.INFO, logger="flagvane")
    with FlagvaneClient(SDK_KEY, base_url=server.base_url, poll_interval=FAST_POLL) as client:
        client.wait_until_ready(WAIT)
        server.forced_status = 503
        wait_for(lambda: server.statuses().count(503) >= 3)
        assert client.bool_value("new-checkout", default=False, context={"targetingKey": "user-in"})
        server.forced_status = None
        wait_for(lambda: any(record.getMessage() == "Flagvane is back online" for record in caplog.records))
    warnings = [record.getMessage() for record in caplog.records if record.levelno == logging.WARNING]
    assert warnings == [
        "Flagvane is offline because the config service answered HTTP 503; serving config version 42 until it recovers"
    ]


def test_a_rejected_sdk_key_is_reported(server: ConfigServer, caplog: pytest.LogCaptureFixture) -> None:
    """A 401 leaves the client on defaults and says the key was rejected, without logging the key."""
    server.forced_status = 401
    with FlagvaneClient(SDK_KEY, base_url=server.base_url) as client:
        assert not client.wait_until_ready(WAIT)
    assert "SDK key was rejected (HTTP 401)" in caplog.text
    assert SDK_KEY not in caplog.text


def test_an_invalid_snapshot_is_not_loaded(server: ConfigServer, caplog: pytest.LogCaptureFixture) -> None:
    """A body that is not a snapshot leaves the client on defaults."""
    server.publish(b"<html>not json</html>")
    with FlagvaneClient(SDK_KEY, base_url=server.base_url) as client:
        assert not client.wait_until_ready(WAIT)
        assert client.bool_value("new-checkout", default=True) is True
    assert "snapshot is invalid" in caplog.text


def test_unusable_flags_return_the_default_with_an_error_code(server: ConfigServer) -> None:
    """Missing flags, wrong types and flags serving no variation fall back to the default."""
    with FlagvaneClient(SDK_KEY, base_url=server.base_url) as client:
        client.wait_until_ready(WAIT)
        missing = client.bool_details("no-such-flag", default=True)
        mismatch = client.number_details("banner-text", 3)
        off = client.bool_details("maintenance-mode", default=True)
    assert (missing.value, missing.error_code) == (True, "FLAG_NOT_FOUND")
    assert (mismatch.value, mismatch.reason, mismatch.error_code) == (3, "ERROR", "TYPE_MISMATCH")
    assert (off.value, off.reason, off.variation_index, off.error_code) == (True, "DISABLED", None, None)


def test_a_refused_pattern_is_reported_once_and_in_the_details(
    server: ConfigServer, caplog: pytest.LogCaptureFixture
) -> None:
    """A flag whose pattern is refused serves the default, warns once and says why in its details."""
    server.publish(refusing_snapshot())
    context: EvaluationContext = {"targetingKey": "user-1", "attributes": {"email": "aaa"}}
    with FlagvaneClient(SDK_KEY, base_url=server.base_url) as client:
        client.wait_until_ready(WAIT)
        assert client.string_value("banner-text", "none", context) == "none"
        assert client.string_value("banner-text", "none", context) == "none"
        details = client.string_details("banner-text", "none", context)
        missing = client.string_details("no-such-flag", "none", context)
    assert (details.reason, details.error_code, details.error_message) == ("ERROR", "MALFORMED_FLAG", REFUSAL)
    assert missing.error_message is None
    warnings = [record.getMessage() for record in caplog.records if record.levelno == logging.WARNING]
    assert warnings == [f'Flagvane served the default for flag "banner-text": {REFUSAL}']


class _RecordingTransport:
    """Answers every request with one fixed response and records when each arrived."""

    def __init__(self, response: HttpResponse | Exception) -> None:
        """Create the transport.

        Args:
            response: The response to return, or an exception to raise.
        """
        self.response = response
        self.sent_at: list[float] = []
        self._lock = threading.Lock()

    def send(self, request: HttpRequest) -> HttpResponse:
        """Record the request and answer it.

        Args:
            request: The request.

        Returns:
            The fixed response.

        Raises:
            Exception: The fixed exception, when one was given.
        """
        assert request.timeout > 0
        with self._lock:
            self.sent_at.append(time.monotonic())
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


def test_never_polls_faster_than_the_configured_interval() -> None:
    """Consecutive polls are at least the poll interval apart, even while every poll fails."""
    interval = 0.1
    transport = _RecordingTransport(HttpResponse(status=500))
    with FlagvaneClient(SDK_KEY, base_url="https://config.invalid", poll_interval=interval, transport=transport):
        wait_for(lambda: len(transport.sent_at) >= 4)
    gaps = [later - earlier for earlier, later in zip(transport.sent_at, transport.sent_at[1:], strict=False)]
    assert min(gaps) >= interval * 0.95


def test_a_failing_transport_does_not_stop_polling() -> None:
    """An unexpected transport exception counts as offline and polling carries on."""
    transport = _RecordingTransport(RuntimeError("boom"))
    with FlagvaneClient(SDK_KEY, base_url="https://config.invalid", poll_interval=FAST_POLL, transport=transport):
        wait_for(lambda: len(transport.sent_at) >= 3)


def test_close_stops_polling_and_keeps_the_last_snapshot(server: ConfigServer) -> None:
    """After close no further requests are sent, and evaluation still uses the loaded snapshot."""
    client = FlagvaneClient(SDK_KEY, base_url=server.base_url, poll_interval=FAST_POLL)
    client.wait_until_ready(WAIT)
    client.close()
    client.close()
    sent = len(server.requests)
    time.sleep(FAST_POLL * 4)
    assert len(server.requests) == sent
    assert client.bool_value("new-checkout", default=False, context={"targetingKey": "user-in"})


def test_the_default_poll_interval_is_sixty_seconds(server: ConfigServer) -> None:
    """Without an explicit interval, only the first poll happens promptly."""
    with FlagvaneClient(SDK_KEY, base_url=server.base_url) as client:
        client.wait_until_ready(WAIT)
        time.sleep(0.2)
    assert len(server.requests) == 1


@pytest.mark.parametrize(
    ("sdk_key", "base_url", "poll_interval", "request_timeout"),
    [
        ("", "https://config.example", 60.0, 10.0),
        (SDK_KEY, "config.example", 60.0, 10.0),
        (SDK_KEY, "https://config.example", 0.0, 10.0),
        (SDK_KEY, "https://config.example", float("nan"), 10.0),
        (SDK_KEY, "https://config.example", 60.0, -1.0),
    ],
)
def test_rejects_invalid_settings(sdk_key: str, base_url: str, poll_interval: float, request_timeout: float) -> None:
    """Empty keys, non-http URLs and non-positive durations raise ValueError."""
    with pytest.raises(ValueError, match="must"):
        FlagvaneClient(sdk_key, base_url=base_url, poll_interval=poll_interval, request_timeout=request_timeout)


def test_follows_the_named_cdn_copy_without_the_sdk_key(server: ConfigServer) -> None:
    """After the config service names a CDN URL, polls read it without the key and revalidate to 304."""
    server.cdn_path = CDN_PATH
    with FlagvaneClient(SDK_KEY, base_url=server.base_url, poll_interval=FAST_POLL) as client:
        wait_for(lambda: len(server.statuses()) >= 4)
        assert client.bool_value("new-checkout", default=False, context={"targetingKey": "user-in"})
    first, cdn_first, cdn_second = server.requests[0], server.requests[1], server.requests[2]
    assert first.path == "/v1/config"
    assert cdn_first.path == CDN_PATH
    assert "authorization" not in cdn_first.headers
    assert cdn_first.status == 200
    assert cdn_second.headers["if-none-match"].startswith('"cdn-')
    assert cdn_second.status == 304


def test_a_failing_cdn_falls_back_to_the_config_service_in_the_same_poll(server: ConfigServer) -> None:
    """A 403 from the CDN, as after a token rotation, sends that poll to the API, which renames the CDN."""
    server.cdn_path = CDN_PATH
    with FlagvaneClient(SDK_KEY, base_url=server.base_url, poll_interval=FAST_POLL) as client:
        wait_for(lambda: CDN_PATH in [request.path for request in server.requests])
        server.cdn_status = 403
        wait_for(lambda: 403 in server.statuses())
        failed = server.statuses().index(403)
        wait_for(lambda: len(server.requests) > failed + 1)
        fallback = server.requests[failed + 1]
        assert fallback.path == "/v1/config"
        assert fallback.headers["authorization"] == f"Bearer {SDK_KEY}"
        assert client.ready


def test_an_unreachable_cdn_falls_back_to_the_config_service(server: ConfigServer) -> None:
    """A CDN URL nothing answers costs no poll: each one still reaches the API and loads the snapshot."""
    server.cdn_path = CDN_PATH
    server.cdn_base = closed_port_url()
    with FlagvaneClient(SDK_KEY, base_url=server.base_url, poll_interval=FAST_POLL) as client:
        assert client.wait_until_ready(WAIT)
        wait_for(lambda: len(server.statuses()) >= 3)
        assert client.ready
    assert {request.path for request in server.requests} == {"/v1/config"}
    assert server.statuses()[1:3] == [304, 304]
