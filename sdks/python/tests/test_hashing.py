"""Tests of client snapshot value digests."""

from __future__ import annotations

import pytest

from flagvane.evaluation import evaluate
from flagvane.evaluation.hashing import is_digest, value_digest

SALT = "salt"


def test_equal_numbers_share_a_digest() -> None:
    """Numbers digest by value, as the engine compares them."""
    assert value_digest(SALT, 1) == value_digest(SALT, 1.0)
    assert value_digest(SALT, -0.0) == value_digest(SALT, 0)


def test_types_never_share_a_digest() -> None:
    """A string, a number and a boolean of the same spelling digest differently."""
    digests = {value_digest(SALT, "1"), value_digest(SALT, 1), value_digest(SALT, value=True)}
    assert len(digests) == len(["string", "number", "boolean"])


@pytest.mark.parametrize("value", [None, [1], {"a": 1}, float("nan"), float("inf")])
def test_values_the_engine_cannot_compare_have_no_digest(value: object) -> None:
    """Null, lists, objects and non-finite numbers are never hashed."""
    assert value_digest(SALT, value) is None


def test_the_salt_keys_the_digest() -> None:
    """The same value digests differently under another salt."""
    assert value_digest(SALT, "user") != value_digest("other", "user")


def test_a_lone_surrogate_digests_as_the_replacement_character() -> None:
    """Text that is not valid Unicode digests as its UTF-8 replacement, as JavaScript encodes it."""
    assert value_digest(SALT, "\ud800") == value_digest(SALT, "\ufffd")


def test_only_lowercase_hex_sha256_is_a_digest() -> None:
    """A digest is 64 lowercase hex characters."""
    digest = value_digest(SALT, "x")
    assert digest is not None
    assert is_digest(digest)
    assert not is_digest(digest.upper())
    assert not is_digest(digest[:-1])
    assert not is_digest(1)


def test_a_hashed_target_needs_the_salt_it_was_hashed_under() -> None:
    """Evaluating under the wrong salt finds no target, so the key is not exposed by a guess."""
    flag = {
        "key": "f",
        "on": True,
        "salt": "s",
        "variations": ["off", "on"],
        "off_variation": 0,
        "fallthrough": {"variation": 0},
        "targets": [{"values": [value_digest(SALT, "vip")], "variation": 1, "hashed": True}],
    }
    context = {"targetingKey": "vip"}
    assert evaluate(flag, context, {}, {}, SALT).variation_index == 1
    assert evaluate(flag, context, {}, {}, "other").variation_index == 0
