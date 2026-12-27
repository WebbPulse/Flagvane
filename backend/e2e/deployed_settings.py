"""What the deployed Lambda alias and API Gateway stage are set to, read without changing either.

The deploy publishes code and moves the `live` alias, and Terraform writes settings to the
function's unpublished version. When the alias is left behind, the API keeps serving old code or
old settings while every deploy reads as green, so these helpers compare the two.

Only the names of environment settings are kept. The repository's logs are public, and an
assertion prints what it compares.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final, NotRequired, Protocol, TypedDict

LIVE_ALIAS: Final = "live"
LATEST_VERSION: Final = "$LATEST"
DEFAULT_STAGE: Final = "$default"

REQUIRED_SETTINGS: Final = frozenset({"RATE_LIMITS_TABLE"})
FORBIDDEN_SETTINGS: Final = frozenset({"IDENTITY_EPHEMERAL_USERS_ENABLED"})

SDK_ROUTE_KEYS: Final = ("GET /v1/config", "POST /v1/evaluate")


class LambdaEnvironment(TypedDict):
    """The environment block of a function configuration."""

    Variables: NotRequired[Mapping[str, str]]


class FunctionConfiguration(TypedDict):
    """The fields of a Lambda function configuration these checks read."""

    Version: str
    CodeSha256: str
    Environment: NotRequired[LambdaEnvironment]


class FunctionConfigurationClient(Protocol):
    """The Lambda call these checks make, as a boto3 Lambda client offers it."""

    def get_function_configuration(self, *, FunctionName: str, Qualifier: str) -> FunctionConfiguration:  # noqa: N803
        """Read one version's configuration.

        Args:
            FunctionName: The function.
            Qualifier: The alias or version.

        Returns:
            The configuration.
        """
        ...


class RouteThrottle(TypedDict):
    """The throttle fields of an API Gateway route's settings."""

    ThrottlingRateLimit: NotRequired[float]
    ThrottlingBurstLimit: NotRequired[int]


class GatewayStage(TypedDict):
    """The fields of an API Gateway stage these checks read."""

    RouteSettings: NotRequired[Mapping[str, RouteThrottle]]


class GatewayStageClient(Protocol):
    """The API Gateway call these checks make, as a boto3 `apigatewayv2` client offers it."""

    def get_stage(self, *, ApiId: str, StageName: str) -> GatewayStage:  # noqa: N803
        """Read one stage.

        Args:
            ApiId: The API.
            StageName: The stage.

        Returns:
            The stage.
        """
        ...


@dataclass(frozen=True)
class DeployedVersion:
    """The code hash and setting names one Lambda version carries.

    Attributes:
        version: The version the qualifier resolved to.
        code_sha: The hash of its code package.
        setting_names: The names of its environment settings, never their values.
    """

    version: str
    code_sha: str
    setting_names: frozenset[str]


def read_deployed_version(client: FunctionConfigurationClient, function_name: str, qualifier: str) -> DeployedVersion:
    """Read one version of a function, dropping every setting's value.

    Args:
        client: The Lambda client.
        function_name: The function.
        qualifier: The alias or version.

    Returns:
        The version's code hash and setting names.
    """
    configuration = client.get_function_configuration(FunctionName=function_name, Qualifier=qualifier)
    variables = configuration.get("Environment", LambdaEnvironment()).get("Variables", {})
    return DeployedVersion(
        version=configuration["Version"],
        code_sha=configuration["CodeSha256"],
        setting_names=frozenset(variables),
    )


def alias_problems(live: DeployedVersion, latest: DeployedVersion) -> tuple[str, ...]:
    """Say how the version behind the live alias differs from what was last deployed and allowed.

    Args:
        live: The version the alias serves.
        latest: The function's unpublished version, which deploys and Terraform write to first.

    Returns:
        One sentence per problem, empty when the alias is current and its settings are allowed.
    """
    problems: list[str] = []
    if live.version == LATEST_VERSION:
        problems.append("The alias serves the unpublished version.")
    if live.code_sha != latest.code_sha:
        problems.append(f"The alias serves version {live.version}, whose code is not the last deployed code.")
    if stale := live.setting_names ^ latest.setting_names:
        problems.append(f"The alias and the last applied settings differ on: {', '.join(sorted(stale))}.")
    if missing := REQUIRED_SETTINGS - live.setting_names:
        problems.append(f"The alias is missing required settings: {', '.join(sorted(missing))}.")
    if forbidden := FORBIDDEN_SETTINGS & live.setting_names:
        problems.append(f"The alias carries settings production must not have: {', '.join(sorted(forbidden))}.")
    return tuple(problems)


def unthrottled_sdk_routes(client: GatewayStageClient, api_id: str) -> tuple[str, ...]:
    """Name the SDK routes with no throttle of their own on the default stage.

    Args:
        client: The API Gateway client.
        api_id: The API.

    Returns:
        The route keys missing a positive rate or burst limit.
    """
    settings = client.get_stage(ApiId=api_id, StageName=DEFAULT_STAGE).get("RouteSettings", {})
    return tuple(
        route_key
        for route_key in SDK_ROUTE_KEYS
        if settings.get(route_key, RouteThrottle()).get("ThrottlingRateLimit", 0) <= 0
        or settings.get(route_key, RouteThrottle()).get("ThrottlingBurstLimit", 0) <= 0
    )
