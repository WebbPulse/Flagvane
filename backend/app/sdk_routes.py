"""The SDK routes: authenticated by an environment's SDK key, never by a user session.

``POST /v1/evaluate`` evaluates one flag for one context with a server SDK key. The key alone
names the org, project and environment, so the path carries none of them. Client keys are
refused: they are meant for browsers and mobile apps and may read only client-side flags.
"""

from dataclasses import dataclass
from typing import Annotated, Final

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from webbpulse.tenancy.core import OrgContext, OrgRole, can_in_org
from webbpulse.tenancy.store import OrgDirectory

from app.evaluation import FlagEvaluator
from app.models import Evaluation, EvaluationRequest
from app.routes import Keys
from app.sdk_keys import SERVER_KIND, SdkPrincipal

EVALUATOR_STATE: Final = "flag_evaluator"
"""The `app.state` attribute holding the `FlagEvaluator`."""

DIRECTORY_STATE: Final = "org_directory"
"""The `app.state` attribute holding the `OrgDirectory`."""

SDK_ROLE: Final[OrgRole] = "viewer"
"""The role an SDK key acts with: it reads its environment and nothing else."""

bearer = HTTPBearer(auto_error=False, description="A server SDK key, sent as `Authorization: Bearer <key>`.")
"""Reads the presented SDK key and documents it in the OpenAPI document."""


@dataclass(frozen=True, slots=True)
class ServerCaller:
    """A verified server SDK key and the org context it acts in.

    Attributes:
        ctx: The org context, acting as the key's environment with the `SDK_ROLE` role.
        principal: The environment the key reads.
    """

    ctx: OrgContext
    principal: SdkPrincipal


def _unauthenticated() -> HTTPException:
    """The 401 for a missing, malformed, unknown or revoked key, or one whose org or environment is gone.

    Returns:
        The exception.
    """
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail={"message": "A valid server SDK key is required.", "error_code": "unauthenticated"},
        headers={"WWW-Authenticate": "Bearer"},
    )


def flag_evaluator(request: Request) -> FlagEvaluator:
    """Return the application's flag evaluator.

    Args:
        request: The incoming request.

    Returns:
        The evaluator held on ``app.state``.
    """
    evaluator: FlagEvaluator = getattr(request.app.state, EVALUATOR_STATE)
    return evaluator


def org_directory(request: Request) -> OrgDirectory:
    """Return the application's org directory.

    Args:
        request: The incoming request.

    Returns:
        The directory held on ``app.state``.
    """
    directory: OrgDirectory = getattr(request.app.state, DIRECTORY_STATE)
    return directory


async def server_caller(
    keys: Keys,
    directory: Annotated[OrgDirectory, Depends(org_directory)],
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> ServerCaller:
    """Verify the presented server SDK key and resolve the org it belongs to.

    Args:
        keys: The SDK key service.
        directory: The org directory.
        credentials: The bearer credentials, or ``None`` when none were sent.

    Returns:
        The caller.

    Raises:
        HTTPException: 401 when the key is missing, unknown or revoked, its org may no longer
            read data, or its environment or project is archived or gone; 403 when it is a client key.
    """
    if credentials is None:
        raise _unauthenticated()
    principal = await keys.resolve(credentials.credentials)
    if principal is None:
        raise _unauthenticated()
    if principal.kind != SERVER_KIND:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"message": "Server-side evaluation needs a server SDK key.", "error_code": "forbidden"},
        )
    org = await directory.get_org(principal.org_id)
    if org is None or not can_in_org(SDK_ROLE, org.status, "data:read"):
        raise _unauthenticated()
    ctx = OrgContext(org=org, user_id=principal.subject, role=SDK_ROLE)
    if not await keys.is_live(ctx, principal):
        raise _unauthenticated()
    return ServerCaller(ctx, principal)


Server = Annotated[ServerCaller, Depends(server_caller)]
Evaluator = Annotated[FlagEvaluator, Depends(flag_evaluator)]

sdk_router = APIRouter(prefix="/v1")


@sdk_router.post("/evaluate", tags=["evaluation"])
async def evaluate_flag(caller: Server, evaluator: Evaluator, body: EvaluationRequest) -> Evaluation:
    """Evaluate one flag for one context in the server SDK key's environment.

    The result is the one a server SDK evaluating the environment's snapshot locally returns:
    the same engine runs on the same rendered config. Every result carries a reason; a
    malformed context or flag yields an ``ERROR`` result with an error code, not a failure.

    Args:
        caller: The verified server SDK key.
        evaluator: The flag evaluator.
        body: The flag key and the evaluation context.

    Returns:
        The served value, variation index, reason, rule id, error code and unmet prerequisite.
    """
    principal = caller.principal
    return await evaluator.evaluate(
        caller.ctx, principal.project_key, principal.environment_key, body.flag_key, body.context
    )
