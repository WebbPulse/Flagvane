"""Unit tests for the production e2e's reading of the deployed alias and gateway stage."""

from dataclasses import replace
from typing import Final

import pytest

from e2e.deployed_settings import (
    LATEST_VERSION,
    LIVE_ALIAS,
    DeployedVersion,
    FunctionConfiguration,
    GatewayStage,
    RouteThrottle,
    alias_problems,
    read_deployed_version,
    unthrottled_sdk_routes,
)

THROTTLE: Final[RouteThrottle] = {"ThrottlingRateLimit": 100.0, "ThrottlingBurstLimit": 200}

LIVE: Final = DeployedVersion(
    version="6", code_sha="sha-current", setting_names=frozenset({"RATE_LIMITS_TABLE", "LOG_LEVEL"})
)
LATEST: Final = replace(LIVE, version=LATEST_VERSION)


class StubLambda:
    """A Lambda client answering one fixed configuration."""

    def __init__(self, configuration: FunctionConfiguration) -> None:
        """Hold the answer.

        Args:
            configuration: What every read answers.
        """
        self.configuration = configuration
        self.reads: list[tuple[str, str]] = []

    def get_function_configuration(self, *, FunctionName: str, Qualifier: str) -> FunctionConfiguration:  # noqa: N803
        """Record the read and answer the fixed configuration.

        Args:
            FunctionName: The function asked for.
            Qualifier: The alias or version asked for.

        Returns:
            The fixed configuration.
        """
        self.reads.append((FunctionName, Qualifier))
        return self.configuration


class StubGateway:
    """An API Gateway client answering one fixed stage."""

    def __init__(self, stage: GatewayStage) -> None:
        """Hold the answer.

        Args:
            stage: What every read answers.
        """
        self.stage = stage

    def get_stage(self, *, ApiId: str, StageName: str) -> GatewayStage:  # noqa: N803
        """Answer the fixed stage.

        Args:
            ApiId: The API asked for.
            StageName: The stage asked for.

        Returns:
            The fixed stage.
        """
        del ApiId, StageName
        return self.stage


def test_reading_a_version_keeps_setting_names_and_drops_values() -> None:
    """A setting's value never reaches the object an assertion could print."""
    client = StubLambda(
        {"Version": "6", "CodeSha256": "sha-current", "Environment": {"Variables": {"LOG_LEVEL": "private-value"}}}
    )

    version = read_deployed_version(client, "api", LIVE_ALIAS)

    assert client.reads == [("api", LIVE_ALIAS)]
    assert version == DeployedVersion("6", "sha-current", frozenset({"LOG_LEVEL"}))
    assert "private-value" not in repr(version)


def test_reading_a_version_without_settings_answers_no_names() -> None:
    """Lambda leaves the environment block out of a function that has none."""
    client = StubLambda({"Version": "1", "CodeSha256": "sha"})

    assert read_deployed_version(client, "api", LIVE_ALIAS).setting_names == frozenset()


def test_a_current_alias_has_no_problems() -> None:
    """The alias passes when it serves the last code with the last settings."""
    assert alias_problems(LIVE, LATEST) == ()


@pytest.mark.parametrize(
    ("live", "latest", "expected"),
    [
        (replace(LIVE, version=LATEST_VERSION), LATEST, "unpublished version"),
        (replace(LIVE, code_sha="sha-old"), LATEST, "not the last deployed code"),
        (LIVE, replace(LATEST, setting_names=LATEST.setting_names | {"NEW_TABLE"}), "differ on: NEW_TABLE"),
        (
            replace(LIVE, setting_names=frozenset({"LOG_LEVEL"})),
            replace(LATEST, setting_names=frozenset({"LOG_LEVEL"})),
            "missing required settings: RATE_LIMITS_TABLE",
        ),
        (
            replace(LIVE, setting_names=LIVE.setting_names | {"IDENTITY_EPHEMERAL_USERS_ENABLED"}),
            replace(LATEST, setting_names=LATEST.setting_names | {"IDENTITY_EPHEMERAL_USERS_ENABLED"}),
            "must not have: IDENTITY_EPHEMERAL_USERS_ENABLED",
        ),
    ],
)
def test_each_alias_fault_is_named(live: DeployedVersion, latest: DeployedVersion, expected: str) -> None:
    """Each way the alias can be wrong yields exactly one problem naming it.

    Args:
        live: The version behind the alias.
        latest: The unpublished version.
        expected: Text the one problem carries.
    """
    (problem,) = alias_problems(live, latest)

    assert expected in problem


@pytest.mark.parametrize(
    ("stage", "expected"),
    [
        ({"RouteSettings": {"GET /v1/config": THROTTLE, "POST /v1/evaluate": THROTTLE}}, ()),
        ({"RouteSettings": {"GET /v1/config": THROTTLE}}, ("POST /v1/evaluate",)),
        (
            {"RouteSettings": {"GET /v1/config": {"ThrottlingRateLimit": 100.0}, "POST /v1/evaluate": THROTTLE}},
            ("GET /v1/config",),
        ),
        ({}, ("GET /v1/config", "POST /v1/evaluate")),
    ],
)
def test_sdk_routes_without_a_throttle_are_named(stage: GatewayStage, expected: tuple[str, ...]) -> None:
    """A route with no settings, or only half a throttle, counts as unthrottled.

    Args:
        stage: The stage the gateway answers.
        expected: The route keys named.
    """
    assert unthrottled_sdk_routes(StubGateway(stage), "api-id") == expected
