"""Tests for server-side evaluation: ``POST /v1/evaluate`` and the evaluator behind it."""

import asyncio
import json
import logging
import time
from collections import Counter
from collections.abc import Callable
from http import HTTPStatus
from typing import Any, Final

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from flagvane.evaluation import BUCKET_COUNT, evaluate
from pydantic import JsonValue, ValidationError
from webbpulse.tenancy.core import Org, OrgContext, OrgId, new_org_id

from app.evaluation import FlagEvaluator
from app.matching import MATCH_BUDGET_SECONDS
from app.models import EvaluationRequest, Flag, FlagEnvironment
from app.snapshot import flag_config
from app.store import NotFoundError
from tests.conformance import CASES, MOMENT, RefusedError, stored
from tests.conftest import OWNER, Tenancy

type Json = dict[str, Any]

EVALUATE: Final = "/v1/evaluate"
CONTEXT_COUNT: Final = 100_000
TOLERANCE: Final = 0.01
SPLIT: Final = [{"variation": 0, "weight": 25_000}, {"variation": 1, "weight": 75_000}]
TARGETING: Final[Json] = {
    "off_variation": 1,
    "fallthrough": {"rollout": {"variations": SPLIT}},
    "targets": [{"values": ["vip"], "variation": 0}],
    "rules": [
        {
            "id": "staff",
            "clauses": [{"attribute": "email", "op": "ends_with", "values": ["@example.com"]}],
            "variation": 0,
        }
    ],
}


def _flag_body(key: str) -> Json:
    """A boolean flag body.

    Args:
        key: The flag key.

    Returns:
        The body.
    """
    return {
        "key": key,
        "name": key,
        "kind": "boolean",
        "variations": [{"value": True}, {"value": False}],
        "defaults": {"on_variation": 0, "off_variation": 1},
    }


class Seeded:
    """A project ``web`` with ``production`` and ``staging`` environments, managed by its owner."""

    def __init__(self, owner: TestClient, org: OrgId) -> None:
        """Create the project and its environments.

        Args:
            owner: A client authenticated as the org owner.
            org: The org.
        """
        self.owner = owner
        self.org = org
        self.project = f"/v1/orgs/{org}/projects/web"
        assert owner.post(f"/v1/orgs/{org}/projects", json={"key": "web", "name": "Web"}).status_code == (
            HTTPStatus.CREATED
        )
        for environment in ("production", "staging"):
            created = owner.post(f"{self.project}/environments", json={"key": environment, "name": environment})
            assert created.status_code == HTTPStatus.CREATED

    def flag(self, key: str, targeting: Json, *, on: bool = True, environment: str = "production") -> None:
        """Create a flag, when it is new, and save its targeting in one environment.

        Args:
            key: The flag key.
            targeting: Its targeting.
            on: Whether it is on.
            environment: The environment to save it in.
        """
        self.owner.post(f"{self.project}/flags", json=_flag_body(key))
        path = f"{self.project}/flags/{key}/environments/{environment}"
        version = self.owner.get(path).json()["version"]
        saved = self.owner.put(path, json={"version": version, "on": on, "targeting": targeting})
        assert saved.status_code == HTTPStatus.OK, saved.text

    def key(self, kind: str = "server", environment: str = "production") -> str:
        """Mint an SDK key.

        Args:
            kind: ``server`` or ``client``.
            environment: The environment it reads.

        Returns:
            Its secret.
        """
        minted = self.owner.post(
            f"{self.project}/environments/{environment}/sdk-keys", json={"kind": kind, "name": "Key"}
        )
        assert minted.status_code == HTTPStatus.CREATED
        secret: str = minted.json()["secret"]
        return secret


@pytest.fixture
def seeded(tenancy: Tenancy, client_for: Callable[[str], TestClient]) -> Seeded:
    """A seeded project in an org owned by `OWNER`.

    Args:
        tenancy: The test tables and stores.
        client_for: Builds authenticated clients.

    Returns:
        The seeded project.
    """
    return Seeded(client_for(OWNER), tenancy.create_org("acme"))


@pytest.fixture
def sdk(application: FastAPI) -> TestClient:
    """A client carrying no user session, as an SDK calls the API.

    Args:
        application: The application under test.

    Returns:
        The client.
    """
    return TestClient(application)


def _evaluate(sdk: TestClient, secret: str, flag_key: str, context: JsonValue) -> Json:
    """Evaluate a flag and return the successful result.

    Args:
        sdk: The SDK client.
        secret: The server key.
        flag_key: The flag.
        context: The evaluation context.

    Returns:
        The result body.
    """
    response = sdk.post(
        EVALUATE, json={"flag_key": flag_key, "context": context}, headers={"Authorization": f"Bearer {secret}"}
    )
    assert response.status_code == HTTPStatus.OK, response.text
    body: Json = response.json()
    return body


def test_a_rule_match_returns_its_rule_id(seeded: Seeded, sdk: TestClient) -> None:
    """A matching rule serves its variation with ``TARGETING_MATCH`` and names the rule."""
    seeded.flag("checkout", TARGETING)

    result = _evaluate(
        sdk, seeded.key(), "checkout", {"targetingKey": "u-1", "attributes": {"email": "ada@example.com"}}
    )

    assert result == {
        "flag_key": "checkout",
        "value": True,
        "variation_index": 0,
        "reason": "TARGETING_MATCH",
        "rule_id": "staff",
        "error_code": None,
        "prerequisite_key": None,
        "flag_version": 1,
    }


def test_an_individual_target_is_served(seeded: Seeded, sdk: TestClient) -> None:
    """A targeted key is served its variation before any rule."""
    seeded.flag("checkout", TARGETING)

    result = _evaluate(sdk, seeded.key(), "checkout", {"targetingKey": "vip"})

    assert (result["variation_index"], result["reason"], result["rule_id"]) == (0, "TARGETING_MATCH", None)


def test_an_off_flag_serves_its_off_variation(seeded: Seeded, sdk: TestClient) -> None:
    """An off flag is ``DISABLED`` and serves its off variation."""
    seeded.flag("checkout", TARGETING, on=False)

    result = _evaluate(sdk, seeded.key(), "checkout", {"targetingKey": "vip"})

    assert (result["value"], result["reason"]) == (False, "DISABLED")


def test_a_never_configured_flag_serves_its_defaults(seeded: Seeded, sdk: TestClient) -> None:
    """A flag never saved in the environment is off at version 0."""
    seeded.owner.post(f"{seeded.project}/flags", json=_flag_body("fresh"))

    result = _evaluate(sdk, seeded.key(), "fresh", {"targetingKey": "u-1"})

    assert (result["value"], result["reason"], result["flag_version"]) == (False, "DISABLED", 0)


def test_rollouts_are_deterministic_and_match_local_evaluation(
    seeded: Seeded, sdk: TestClient, tenancy: Tenancy
) -> None:
    """Repeated calls agree, and each equals the SDK engine run on the rendered snapshot config."""
    seeded.flag("checkout", TARGETING)
    secret = seeded.key()
    org = asyncio.run(tenancy.directory.get_org(seeded.org))
    assert org is not None
    ctx = OrgContext(org=org, user_id=OWNER, role="owner")
    flag, configuration = asyncio.run(tenancy.store.get_flag_in_environment(ctx, "web", "checkout", "production"))
    local = flag_config(flag, configuration)

    for index in range(40):
        context: Json = {"targetingKey": f"user-{index}"}
        first = _evaluate(sdk, secret, "checkout", context)
        second = _evaluate(sdk, secret, "checkout", context)
        expected = evaluate(local, context, {}, {})
        assert first == second
        assert (first["variation_index"], first["reason"]) == (expected.variation_index, expected.reason)
        assert first["reason"] == "SPLIT"


def test_an_unmet_prerequisite_turns_the_flag_off(seeded: Seeded, sdk: TestClient) -> None:
    """A prerequisite serving another variation turns the flag off and is named."""
    seeded.flag("payments", {"off_variation": 1, "fallthrough": {"variation": 1}})
    seeded.flag("checkout", {**TARGETING, "prerequisites": [{"key": "payments", "variation": 0}]})

    result = _evaluate(sdk, seeded.key(), "checkout", {"targetingKey": "vip"})

    assert (result["reason"], result["prerequisite_key"], result["value"]) == ("DISABLED", "payments", False)


def test_a_met_prerequisite_chain_is_followed(seeded: Seeded, sdk: TestClient) -> None:
    """Prerequisites of prerequisites are loaded, and a met chain lets targeting run."""
    seeded.flag("platform", {"fallthrough": {"variation": 0}})
    seeded.flag("payments", {"fallthrough": {"variation": 0}, "prerequisites": [{"key": "platform", "variation": 0}]})
    seeded.flag("checkout", {**TARGETING, "prerequisites": [{"key": "payments", "variation": 0}]})

    result = _evaluate(sdk, seeded.key(), "checkout", {"targetingKey": "vip"})

    assert (result["reason"], result["prerequisite_key"]) == ("TARGETING_MATCH", None)


def test_a_prerequisite_cycle_is_an_error_result(seeded: Seeded, sdk: TestClient) -> None:
    """A prerequisite cycle yields an ``ERROR`` result, not a failure or a hang."""
    seeded.flag("a", {"fallthrough": {"variation": 0}, "prerequisites": [{"key": "b", "variation": 0}]})
    seeded.flag("b", {"fallthrough": {"variation": 0}, "prerequisites": [{"key": "a", "variation": 0}]})

    result = _evaluate(sdk, seeded.key(), "a", {"targetingKey": "u-1"})

    assert (result["reason"], result["error_code"]) == ("ERROR", "PREREQUISITE_CYCLE")


def test_many_slow_rules_in_one_request_share_one_cpu_budget(seeded: Seeded, sdk: TestClient) -> None:
    """Slow rules across a flag and its prerequisite cost one budget in total, then answer ``ERROR``."""
    rules = [
        {
            "id": f"slow-{index}",
            "clauses": [{"attribute": "name", "op": "matches", "values": ["(?:.+a|.+a|.+a)(?=b)"]}],
            "variation": 0,
        }
        for index in range(100)
    ]
    seeded.flag("slow", {"fallthrough": {"variation": 0}, "rules": rules})
    seeded.flag(
        "checkout",
        {"fallthrough": {"variation": 0}, "rules": rules, "prerequisites": [{"key": "slow", "variation": 0}]},
    )
    secret = seeded.key()
    started = time.process_time()

    result = _evaluate(sdk, secret, "checkout", {"targetingKey": "u-1", "attributes": {"name": "a" * 1024}})

    assert (result["reason"], result["error_code"]) == ("ERROR", "MALFORMED_FLAG")
    assert time.process_time() - started < 2 * MATCH_BUDGET_SECONDS


def test_an_archived_prerequisite_is_unmet(seeded: Seeded, sdk: TestClient) -> None:
    """An archived prerequisite flag is treated as missing, so unmet."""
    seeded.flag("payments", {"fallthrough": {"variation": 0}})
    seeded.flag("checkout", {**TARGETING, "prerequisites": [{"key": "payments", "variation": 0}]})
    assert seeded.owner.post(f"{seeded.project}/flags/payments/archive", json={"version": 1}).status_code == (
        HTTPStatus.OK
    )

    result = _evaluate(sdk, seeded.key(), "checkout", {"targetingKey": "vip"})

    assert (result["reason"], result["prerequisite_key"]) == ("DISABLED", "payments")


def test_a_malformed_context_is_an_error_result(seeded: Seeded, sdk: TestClient) -> None:
    """A context the engine refuses yields ``ERROR`` with ``INVALID_CONTEXT`` and no value."""
    seeded.flag("checkout", TARGETING)

    result = _evaluate(sdk, seeded.key(), "checkout", {"targetingKey": 7})

    assert (result["reason"], result["error_code"], result["value"]) == ("ERROR", "INVALID_CONTEXT", None)


def _metric_documents(output: str) -> list[Json]:
    """Read the metric documents written to stdout.

    Args:
        output: The captured output.

    Returns:
        Each embedded metric document, in order.
    """
    documents: list[Json] = [json.loads(line) for line in output.splitlines() if line.startswith('{"_aws"')]
    return documents


@pytest.mark.parametrize(
    ("targeting", "context", "error_code"),
    [
        (TARGETING, {"targetingKey": 7, "attributes": {"email": "private@example.com"}}, "INVALID_CONTEXT"),
        (
            {**TARGETING, "prerequisites": [{"key": "checkout-dependency", "variation": 0}]},
            {"targetingKey": "private-subject", "attributes": {"email": "private@example.com"}},
            "PREREQUISITE_CYCLE",
        ),
    ],
)
def test_an_error_result_is_logged_and_counted_by_error_code(  # noqa: PLR0913, PLR0917
    seeded: Seeded,
    sdk: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
    targeting: Json,
    context: Json,
    error_code: str,
) -> None:
    """An ``ERROR`` writes one log line and one count, with no rule, context or key in either."""
    seeded.flag("checkout-dependency", {**TARGETING, "prerequisites": [{"key": "checkout", "variation": 0}]})
    seeded.flag("checkout", targeting)
    secret = seeded.key()
    monkeypatch.setenv("ENVIRONMENT", "staging")
    monkeypatch.delenv("TESTING", raising=False)
    capsys.readouterr()
    caplog.clear()

    with caplog.at_level(logging.WARNING, logger="app.evaluation"):
        result = _evaluate(sdk, secret, "checkout", context)

    assert (result["reason"], result["error_code"]) == ("ERROR", error_code)
    records = [record for record in caplog.records if record.name == "app.evaluation"]
    assert len(records) == 1
    standard = vars(logging.makeLogRecord({})).keys() | {"message", "asctime"}
    assert {key: value for key, value in vars(records[0]).items() if key not in standard} == {
        "event": "evaluation.error",
        "org_id": seeded.org,
        "environment_key": "production",
        "flag_key": "checkout",
        "error_code": error_code,
    }
    assert records[0].getMessage() == "A flag evaluation returned an error."
    documents = _metric_documents(capsys.readouterr().out)
    assert len(documents) == 1
    directive = documents[0].pop("_aws")
    assert directive["CloudWatchMetrics"] == [
        {
            "Namespace": "Flagvane/Evaluation",
            "Dimensions": [["ErrorCode"]],
            "Metrics": [{"Name": "EvaluationErrors", "Unit": "Count"}],
        }
    ]
    assert documents[0] == {"ErrorCode": error_code, "EvaluationErrors": 1.0}


def test_a_successful_result_is_neither_logged_nor_counted(
    seeded: Seeded,
    sdk: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """An evaluation that serves a variation adds nothing to the error log or metric."""
    seeded.flag("checkout", TARGETING)
    secret = seeded.key()
    monkeypatch.setenv("ENVIRONMENT", "staging")
    monkeypatch.delenv("TESTING", raising=False)
    capsys.readouterr()

    with caplog.at_level(logging.WARNING, logger="app.evaluation"):
        result = _evaluate(sdk, secret, "checkout", {"targetingKey": "vip"})

    assert result["reason"] == "TARGETING_MATCH"
    assert [record for record in caplog.records if record.name == "app.evaluation"] == []
    assert _metric_documents(capsys.readouterr().out) == []


def test_the_key_reads_only_its_own_environment(seeded: Seeded, sdk: TestClient) -> None:
    """A key evaluates its environment's configuration, not another's."""
    seeded.flag("checkout", TARGETING, environment="production")
    seeded.flag("checkout", {"fallthrough": {"variation": 1}}, environment="staging")

    production = _evaluate(sdk, seeded.key(environment="production"), "checkout", {"targetingKey": "vip"})
    staging = _evaluate(sdk, seeded.key(environment="staging"), "checkout", {"targetingKey": "vip"})

    assert (production["value"], staging["value"]) == (True, False)


@pytest.mark.parametrize("archive", [False, True])
def test_an_unknown_or_archived_flag_is_not_found(seeded: Seeded, sdk: TestClient, *, archive: bool) -> None:
    """A flag that does not exist, or is archived, answers 404."""
    seeded.flag("checkout", TARGETING)
    if archive:
        seeded.owner.post(f"{seeded.project}/flags/checkout/archive", json={"version": 1})
    flag_key = "checkout" if archive else "missing"

    response = sdk.post(
        EVALUATE,
        json={"flag_key": flag_key, "context": {"targetingKey": "u-1"}},
        headers={"Authorization": f"Bearer {seeded.key()}"},
    )

    assert response.status_code == HTTPStatus.NOT_FOUND


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer not-a-key"}, {"Authorization": "Basic abc"}])
def test_a_missing_or_unknown_key_is_unauthenticated(seeded: Seeded, sdk: TestClient, headers: dict[str, str]) -> None:
    """Without a valid key the route answers 401 with a bearer challenge."""
    seeded.flag("checkout", TARGETING)

    response = sdk.post(EVALUATE, json={"flag_key": "checkout", "context": {}}, headers=headers)

    assert response.status_code == HTTPStatus.UNAUTHORIZED
    assert response.headers["www-authenticate"] == "Bearer"


def test_a_revoked_key_is_unauthenticated(seeded: Seeded, sdk: TestClient) -> None:
    """A revoked server key stops evaluating at once."""
    seeded.flag("checkout", TARGETING)
    keys = f"{seeded.project}/environments/production/sdk-keys"
    minted = seeded.owner.post(keys, json={"kind": "server", "name": "Key"}).json()
    seeded.owner.post(f"{keys}/{minted['id']}/revoke")

    response = sdk.post(
        EVALUATE,
        json={"flag_key": "checkout", "context": {}},
        headers={"Authorization": f"Bearer {minted['secret']}"},
    )

    assert response.status_code == HTTPStatus.UNAUTHORIZED


def test_a_client_key_is_forbidden(seeded: Seeded, sdk: TestClient) -> None:
    """Server-side evaluation refuses client keys with 403."""
    seeded.flag("checkout", TARGETING)

    response = sdk.post(
        EVALUATE,
        json={"flag_key": "checkout", "context": {}},
        headers={"Authorization": f"Bearer {seeded.key('client')}"},
    )

    assert response.status_code == HTTPStatus.FORBIDDEN


@pytest.mark.parametrize(
    "body",
    [
        {"flag_key": "checkout"},
        {"flag_key": "Not A Key", "context": {}},
        {"flag_key": "checkout", "context": []},
        {"flag_key": "checkout", "context": {"targetingKey": "u-1", "attributes": {"email": "a" * 10_000}}},
    ],
)
def test_a_malformed_request_is_refused(seeded: Seeded, sdk: TestClient, body: Json) -> None:
    """A request without a valid flag key and context object, or with a 10 KB string, answers 422."""
    response = sdk.post(EVALUATE, json=body, headers={"Authorization": f"Bearer {seeded.key()}"})

    assert response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY


def test_the_openapi_document_lists_the_evaluate_route(sdk: TestClient) -> None:
    """The OpenAPI document lists the evaluate route."""
    assert EVALUATE in sdk.get("/openapi.json").json()["paths"]


class _FixtureSource:
    """An in-memory flag source holding the stored flags of one conformance case."""

    def __init__(self, flags: dict[str, tuple[Flag, FlagEnvironment]]) -> None:
        """Hold the flags.

        Args:
            flags: Stored flags and their configurations keyed by flag key.
        """
        self._flags = flags

    async def get_flag_in_environment(
        self, ctx: OrgContext, project_key: str, flag_key: str, environment_key: str
    ) -> tuple[Flag, FlagEnvironment]:
        """Read a flag.

        Args:
            ctx: Unused.
            project_key: Unused.
            flag_key: The flag.
            environment_key: Unused.

        Returns:
            The flag and its configuration.

        Raises:
            NotFoundError: When the case holds no such flag.
        """
        del ctx, project_key, environment_key
        if flag_key not in self._flags:
            raise NotFoundError(flag_key)
        return self._flags[flag_key]


FIXTURE_CTX: Final = OrgContext(
    org=Org(org_id=new_org_id(), slug="acme", name="Acme", status="active", created_at=MOMENT),
    user_id="sdk:project:production",
    role="viewer",
)


def _source(case: Json) -> _FixtureSource:
    """Store a conformance case's flag and prerequisite flags as the API would.

    Args:
        case: The conformance case.

    Returns:
        The source.

    Raises:
        RefusedError: When the API would refuse the case's flag or one of its prerequisites.
    """
    flags: dict[str, tuple[Flag, FlagEnvironment]] = {}
    for raw in [*case.get("flags", {}).values(), case["flag"]]:
        flag, configuration = stored(raw)
        flags[flag.key] = (flag, configuration)
    return _FixtureSource(flags)


@pytest.mark.parametrize(("name", "case"), CASES, ids=[name for name, _ in CASES])
def test_the_server_evaluator_passes_the_conformance_fixtures(name: str, case: Json) -> None:
    """Every fixture the API can store evaluates server-side exactly as the fixture expects.

    A fixture the API cannot hold, because it refuses the flag or the context, must be one
    whose expected result is an ``ERROR``.
    """
    del name
    if case.get("segments", {}) != {}:
        pytest.skip("The API does not store segments yet.")
    raw = case["flag"]
    if isinstance(raw, dict) and raw.get("salt") == "":
        pytest.skip("The service generates every salt, never an empty one.")
    try:
        source = _source(case)
        request = EvaluationRequest.model_validate({"flag_key": raw["key"], "context": case["context"]})
    except (RefusedError, ValidationError, KeyError, TypeError, AttributeError):
        assert case["expected"]["reason"] == "ERROR"
        return

    result = asyncio.run(
        FlagEvaluator(source).evaluate(FIXTURE_CTX, "project", "production", request.flag_key, request.context)
    )

    expected = {"rule_id": None, "error_code": None, "prerequisite_key": None, **case["expected"]}
    actual = result.model_dump(exclude={"flag_key", "flag_version"})
    assert json.dumps(actual, sort_keys=True) == json.dumps(expected, sort_keys=True)


def test_server_rollouts_land_within_one_percent_over_100k_contexts() -> None:
    """Over 100k contexts, a stored 25/75 rollout serves each variation within one point of its weight."""
    flag, configuration = stored(
        {
            "key": "checkout",
            "on": True,
            "salt": "0123456789abcdef0123456789abcdef",
            "variations": [True, False],
            "fallthrough": {"rollout": {"variations": SPLIT}},
        }
    )
    config = flag_config(flag, configuration)

    served = Counter(
        evaluate(config, {"targetingKey": f"user-{index}"}, {}, {}).variation_index for index in range(CONTEXT_COUNT)
    )

    for entry in SPLIT:
        share = served[entry["variation"]] / CONTEXT_COUNT
        assert abs(share - entry["weight"] / BUCKET_COUNT) <= TOLERANCE, served
