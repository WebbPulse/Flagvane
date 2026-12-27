"""Tests of the snapshot wire format: the schema, its examples and the SDK's parser."""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Final

import pytest
from jsonschema import Draft202012Validator

from flagvane import SnapshotError, parse_snapshot
from tests.config_server import EXAMPLES, example

if TYPE_CHECKING:
    from flagvane import JSONValue

SCHEMA: Final = Path(EXAMPLES).parent / "schema.json"
EXAMPLE_NAMES: Final = sorted(path.stem for path in EXAMPLES.glob("*.json"))


def _validator() -> Draft202012Validator:
    """Load the snapshot schema.

    Returns:
        A validator for it.
    """
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def test_there_are_examples() -> None:
    """The examples cover an empty, a server-key and a client-key snapshot."""
    assert EXAMPLE_NAMES == ["client", "empty", "server"]


@pytest.mark.parametrize("name", EXAMPLE_NAMES)
def test_every_example_matches_the_schema_and_parses(name: str) -> None:
    """Each example is valid against the schema and accepted by the parser."""
    document = example(name)
    errors = [error.message for error in _validator().iter_errors(document)]
    assert errors == []
    snapshot = parse_snapshot(json.dumps(document))
    assert snapshot.project == "web"
    assert snapshot.environment == "production"
    flags = document["flags"]
    assert isinstance(flags, dict)
    assert set(snapshot.flags) == set(flags)


def test_the_client_example_strips_server_only_data() -> None:
    """The client-key variant omits server-only flags and segment member lists."""
    client = example("client")
    flags = client["flags"]
    segments = client["segments"]
    assert isinstance(flags, dict)
    assert isinstance(segments, dict)
    assert "internal-tools" not in flags
    for segment in segments.values():
        assert isinstance(segment, dict)
        assert "included" not in segment
        assert "excluded" not in segment


def test_the_client_example_publishes_digests_not_targeted_keys() -> None:
    """The client example is schema version 2, and its targeted key and eq value are digests."""
    client = example("client")
    body = json.dumps(client)
    assert client["schema_version"] == 2
    assert '"user-vip"' not in body
    assert '"pro"' not in body
    snapshot = parse_snapshot(body)
    assert snapshot.hash_salt == client["hash_salt"]
    assert parse_snapshot(json.dumps(example("server"))).hash_salt is None


@pytest.mark.parametrize(
    "mutation",
    [
        {"schema_version": 3},
        {"schema_version": 2},
        {"hash_salt": "s"},
        {"version": -1},
        {"flags": []},
        {"project": ""},
        {"unexpected": True},
    ],
)
def test_the_schema_rejects_malformed_envelopes(mutation: dict[str, JSONValue]) -> None:
    """Wrong versions, types, empty keys and unknown members are invalid."""
    assert not _validator().is_valid({**example("empty"), **mutation})


def test_the_schema_rejects_a_rule_serving_both_a_variation_and_a_rollout() -> None:
    """A rule serves exactly one of a variation or a rollout."""
    document = example("empty")
    document["flags"] = {
        "f": {
            "key": "f",
            "on": True,
            "salt": "s",
            "variations": [True, False],
            "fallthrough": {"variation": 0},
            "rules": [
                {
                    "id": "r",
                    "clauses": [],
                    "variation": 0,
                    "rollout": {"variations": [{"variation": 0, "weight": 100000}]},
                }
            ],
        }
    }
    assert not _validator().is_valid(document)


@pytest.mark.parametrize(
    ("body", "message"),
    [
        (b"not json", "not valid JSON"),
        (b"[]", "snapshot must be a JSON object"),
        (b'{"schema_version": 3}', "unsupported schema_version 3; this SDK reads 1 to 2"),
        (
            b'{"schema_version": 2, "version": 1, "project": "p", "environment": "e", "flags": {}, "segments": {}}',
            "hash_salt must be",
        ),
        (b'{"schema_version": true}', "schema_version must be a non-negative integer"),
        (b'{"schema_version": 1, "version": 1.5}', "version must be a non-negative integer"),
        (b'{"schema_version": 1, "version": 1, "project": "p", "environment": ""}', "environment must be"),
        (
            b'{"schema_version": 1, "version": 1, "project": "p", "environment": "e", "flags": {"a": []}}',
            "flags.a must be a JSON object",
        ),
        (
            b'{"schema_version": 1, "version": 1, "project": "p", "environment": "e", "flags": {"a": {"key": "b"}}}',
            "flags.a.key must equal its member name",
        ),
        (
            b'{"schema_version": 1, "version": 1, "project": "p", "environment": "e", "flags": {}}',
            "segments must be a JSON object",
        ),
    ],
)
def test_the_parser_rejects_malformed_envelopes(body: bytes, message: str) -> None:
    """The parser names what is wrong with the envelope."""
    with pytest.raises(SnapshotError, match=message):
        parse_snapshot(body)


def test_the_parser_leaves_flag_validation_to_the_engine() -> None:
    """A malformed flag still parses, so it can fail alone at evaluation time."""
    body = (
        b'{"schema_version": 1, "version": 0, "project": "p", "environment": "e", "flags": {"a": {}}, "segments": {}}'
    )
    assert parse_snapshot(body).flags == {"a": {}}
