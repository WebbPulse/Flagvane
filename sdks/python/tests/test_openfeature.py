"""Tests of the OpenFeature provider through the OpenFeature SDK's public client."""

from __future__ import annotations

import importlib
import json
import subprocess
import sys
from datetime import datetime, timezone
from typing import TYPE_CHECKING

import pytest
from openfeature import api
from openfeature.evaluation_context import EvaluationContext
from openfeature.exception import ErrorCode
from openfeature.flag_evaluation import Reason

from flagvane import FlagvaneClient, HttpRequest, HttpResponse
from flagvane.openfeature import FlagvaneProvider, to_flagvane_context
from tests.config_server import REFUSAL, SDK_KEY, example, refusing_snapshot

if TYPE_CHECKING:
    from collections.abc import Iterator

    from openfeature.client import OpenFeatureClient

    from flagvane import JSONValue


class _SnapshotTransport:
    """Serves one snapshot document to every request."""

    def __init__(self, document: dict[str, JSONValue] | None) -> None:
        """Create the transport.

        Args:
            document: The snapshot, or ``None`` to answer 503.
        """
        self._document = document

    def send(self, request: HttpRequest) -> HttpResponse:
        """Answer with the snapshot.

        Args:
            request: The request.

        Returns:
            A 200 with the snapshot, or a 503 when there is none.
        """
        assert request.headers["Authorization"] == f"Bearer {SDK_KEY}"
        if self._document is None:
            return HttpResponse(status=503)
        return HttpResponse(status=200, headers={"etag": '"v"'}, body=json.dumps(self._document).encode())


def _flags(document: dict[str, JSONValue] | None) -> Iterator[OpenFeatureClient]:
    """Register a Flagvane provider serving a document and yield an OpenFeature client.

    Args:
        document: The snapshot, or ``None`` for an unreachable service.

    Yields:
        The OpenFeature client.
    """
    client = FlagvaneClient(SDK_KEY, base_url="https://config.invalid", transport=_SnapshotTransport(document))
    api.set_provider(FlagvaneProvider(client, ready_timeout=5.0))
    try:
        yield api.get_client()
    finally:
        api.shutdown()


@pytest.fixture
def flags() -> Iterator[OpenFeatureClient]:
    """Register a provider serving the server-key example.

    Yields:
        The OpenFeature client.
    """
    yield from _flags(example("server"))


def test_resolves_every_type(flags: OpenFeatureClient) -> None:
    """Boolean, string, integer, float and object flags resolve through the provider."""
    beta = EvaluationContext(targeting_key="user-in")
    assert flags.get_boolean_value("new-checkout", default_value=False, evaluation_context=beta) is True
    assert (
        flags.get_string_value("banner-text", "x", EvaluationContext(targeting_key="user-vip")) == "Welcome back, VIP"
    )
    assert flags.get_integer_value("max-items", 0) == 10
    assert flags.get_float_value("max-items", 0.0) == 10.0
    assert flags.get_object_value("checkout-layout", {}, beta) == {"columns": 2, "theme": "dark"}


def test_details_carry_the_reason_variant_and_rule(flags: OpenFeatureClient) -> None:
    """The variation index becomes the variant and the rule id becomes metadata."""
    details = flags.get_boolean_details(
        "new-checkout", default_value=False, evaluation_context=EvaluationContext("user-in")
    )
    assert details.reason == Reason.TARGETING_MATCH
    assert details.variant == "1"
    assert details.flag_metadata == {"rule_id": "beta-users"}


def test_a_refused_pattern_is_named_in_the_error_message() -> None:
    """A flag whose pattern is refused resolves to the default with a message naming the pattern."""
    for flags in _flags(refusing_snapshot()):
        details = flags.get_string_details("banner-text", "none", EvaluationContext("user-1", {"email": "aaa"}))
        assert (details.value, details.reason, details.error_message) == ("none", Reason.ERROR, REFUSAL)


def test_type_and_lookup_errors_map_to_openfeature_codes(flags: OpenFeatureClient) -> None:
    """Missing flags, wrong types and non-integer numbers resolve to the default with an error code."""
    missing = flags.get_boolean_details("no-such-flag", default_value=True)
    wrong = flags.get_string_details("new-checkout", "x", EvaluationContext("user-in"))
    fraction = flags.get_integer_details("max-items", 1, EvaluationContext("o", {"kind": "org", "seats": 500}))
    assert (missing.value, missing.error_code) == (True, ErrorCode.FLAG_NOT_FOUND)
    assert (wrong.value, wrong.error_code) == ("x", ErrorCode.TYPE_MISMATCH)
    assert (fraction.value, fraction.error_code) == (1, ErrorCode.TYPE_MISMATCH)


def test_object_values_containing_null_are_a_type_mismatch() -> None:
    """OpenFeature objects cannot carry null, so such a value resolves to the default."""
    document = example("empty")
    document["flags"] = {
        "nullable": {
            "key": "nullable",
            "on": True,
            "salt": "s",
            "variations": [{"a": None}],
            "fallthrough": {"variation": 0},
        }
    }
    for flags in _flags(document):
        details = flags.get_object_details("nullable", {"a": 1})
        assert (details.value, details.error_code) == ({"a": 1}, ErrorCode.TYPE_MISMATCH)


def test_an_unreachable_service_resolves_defaults_as_not_ready() -> None:
    """Before any snapshot loads, every flag resolves to its default with PROVIDER_NOT_READY."""
    for flags in _flags(None):
        details = flags.get_object_details("checkout-layout", [1])
        assert (details.value, details.error_code) == ([1], ErrorCode.PROVIDER_NOT_READY)


def test_converts_single_and_multi_kind_contexts() -> None:
    """The kind attribute picks the kind; multi makes mapping attributes into parts; datetimes become ISO 8601."""
    moment = datetime(2026, 12, 9, tzinfo=timezone.utc)
    assert to_flagvane_context(None) == {}
    assert to_flagvane_context(EvaluationContext("o-1", {"kind": "org", "joined": moment, "tags": ["a"]})) == {
        "kind": "org",
        "targetingKey": "o-1",
        "attributes": {"joined": "2026-12-09T00:00:00+00:00", "tags": ["a"]},
    }
    multi = EvaluationContext(
        None, {"kind": "multi", "user": {"targetingKey": "u-1", "plan": "pro"}, "org": {"seats": 5}, "ignored": 1}
    )
    assert to_flagvane_context(multi) == {
        "kind": "multi",
        "contexts": {
            "user": {"targetingKey": "u-1", "attributes": {"plan": "pro"}},
            "org": {"attributes": {"seats": 5}},
        },
    }


def test_the_base_package_never_imports_openfeature() -> None:
    """Importing flagvane leaves openfeature unimported, so the base install needs nothing."""
    code = "import sys, flagvane; sys.exit('openfeature' in sys.modules)"
    assert subprocess.run([sys.executable, "-c", code], check=False).returncode == 0  # noqa: S603


def test_a_missing_extra_names_the_install_command(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without openfeature-sdk, importing the provider explains how to install it."""
    for name in [module for module in sys.modules if module == "openfeature" or module.startswith("openfeature.")]:
        monkeypatch.setitem(sys.modules, name, None)
    monkeypatch.delitem(sys.modules, "flagvane.openfeature")
    with pytest.raises(ImportError, match=r"flagvane\[openfeature\]"):
        importlib.import_module("flagvane.openfeature")
