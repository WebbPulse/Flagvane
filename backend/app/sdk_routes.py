"""The SDK routes: authenticated by an environment's SDK key, never by a user session.

The key alone names the org, project and environment, so no path carries any of them.

- ``GET /v1/config`` serves the key's environment as a config snapshot for local evaluation,
  with a strong content-addressed ETag and ``304 Not Modified`` to a matching
  ``If-None-Match``. A client key gets the client snapshot: client-side flags only, and no
  segment member lists. When snapshots are published to a CDN, the response names the key's
  CDN copy in `SNAPSHOT_URL_HEADER`, so the SDK polls that instead and comes back here only
  when the CDN path stops answering.
- ``POST /v1/evaluate`` evaluates one flag for one context with a server SDK key. Client keys
  are refused: they are meant for browsers and mobile apps and may read only client-side flags.
  Each evaluation counts once on the org's ``flag.evaluations`` meter, in process, flushed to
  DynamoDB after a response once a minute.
"""

from dataclasses import dataclass
from typing import Annotated, Final

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Request, Response, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from webbpulse.tenancy.core import OrgContext, OrgRole, can_in_org
from webbpulse.tenancy.store import OrgDirectory

from app.config import get_settings
from app.evaluation import FlagEvaluator
from app.models import Evaluation, EvaluationRequest
from app.publisher import latest_key
from app.routes import Keys, Store
from app.sdk_keys import SERVER_KIND, SdkKeyService, SdkPrincipal
from app.sdk_rate_limit import SdkRateLimits, sdk_rate_limits
from app.snapshot import SnapshotVariant, encode_snapshot
from app.store import FlagStore
from app.usage import METER_STATE, EvaluationMeter

EVALUATOR_STATE: Final = "flag_evaluator"
"""The `app.state` attribute holding the `FlagEvaluator`."""

DIRECTORY_STATE: Final = "org_directory"
"""The `app.state` attribute holding the `OrgDirectory`."""

SDK_ROLE: Final[OrgRole] = "viewer"
"""The role an SDK key acts with: it reads its environment and nothing else."""

CONFIG_CACHE_CONTROL: Final = "private, no-cache"
"""Cache-Control of the config response: per key, and revalidated on every poll."""

SNAPSHOT_URL_HEADER: Final = "Flagvane-Snapshot-URL"
"""The config response header naming the key's CDN copy of its snapshot."""

bearer = HTTPBearer(auto_error=False, description="An SDK key, sent as `Authorization: Bearer <key>`.")
"""Reads the presented SDK key and documents it in the OpenAPI document."""


@dataclass(frozen=True, slots=True)
class SdkCaller:
    """A verified SDK key and the org context it acts in.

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
        detail={"message": "A valid SDK key is required.", "error_code": "unauthenticated"},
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


def evaluation_meter(request: Request) -> EvaluationMeter:
    """Return the application's evaluation meter.

    Args:
        request: The incoming request.

    Returns:
        The meter held on ``app.state``.
    """
    meter: EvaluationMeter = getattr(request.app.state, METER_STATE)
    return meter


def org_directory(request: Request) -> OrgDirectory:
    """Return the application's org directory.

    Args:
        request: The incoming request.

    Returns:
        The directory held on ``app.state``.
    """
    directory: OrgDirectory = getattr(request.app.state, DIRECTORY_STATE)
    return directory


async def _verified_caller(
    keys: SdkKeyService,
    directory: OrgDirectory,
    limits: SdkRateLimits,
    credentials: HTTPAuthorizationCredentials | None,
    method: str,
) -> SdkCaller | None:
    """Verify the presented SDK key, counting a verified one against its key and org rate limits.

    Args:
        keys: The SDK key service.
        directory: The org directory.
        limits: The SDK rate limits.
        credentials: The bearer credentials, or ``None`` when none were sent.
        method: The request method.

    Returns:
        The caller, or ``None`` when the key does not authenticate.
    """
    if credentials is None:
        return None
    principal = await keys.resolve(credentials.credentials)
    if principal is None:
        return None
    await limits.check_key(credentials.credentials, principal, method)
    org = await directory.get_org(principal.org_id)
    if org is None or not can_in_org(SDK_ROLE, org.status, "data:read"):
        return None
    ctx = OrgContext(org=org, user_id=principal.subject, role=SDK_ROLE)
    if not await keys.is_live(ctx, principal):
        return None
    return SdkCaller(ctx, principal)


async def sdk_caller(
    request: Request,
    keys: Keys,
    directory: Annotated[OrgDirectory, Depends(org_directory)],
    limits: Annotated[SdkRateLimits, Depends(sdk_rate_limits)],
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> SdkCaller:
    """Verify the presented SDK key, of either kind, and resolve the org it belongs to.

    Args:
        request: The incoming request.
        keys: The SDK key service.
        directory: The org directory.
        limits: The SDK rate limits.
        credentials: The bearer credentials, or ``None`` when none were sent.

    Returns:
        The caller.

    Raises:
        HTTPException: 429 when the client address has spent its failed authentications, or the
            key or its org its quota for the route; 401 when the key is missing, unknown or revoked, its
            org may no longer read data, or its environment or project is archived or gone.
    """
    limits.guard_address(request)
    caller = await _verified_caller(keys, directory, limits, credentials, request.method)
    if caller is None:
        await limits.record_failure(request)
        raise _unauthenticated()
    return caller


async def server_caller(caller: Annotated[SdkCaller, Depends(sdk_caller)]) -> SdkCaller:
    """Require that the verified SDK key is a server key.

    Args:
        caller: The verified SDK key.

    Returns:
        The caller.

    Raises:
        HTTPException: 403 when it is a client key.
    """
    if caller.principal.kind != SERVER_KIND:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"message": "Server-side evaluation needs a server SDK key.", "error_code": "forbidden"},
        )
    return caller


def _etag_matches(if_none_match: str | None, etag: str) -> bool:
    """Whether an ``If-None-Match`` header matches an ETag, by the weak comparison RFC 9110 sets for it.

    Args:
        if_none_match: The header, or ``None`` when absent.
        etag: The current strong ETag.

    Returns:
        True when the header is ``*`` or lists the ETag, with or without a ``W/`` prefix.
    """
    if if_none_match is None:
        return False
    candidates = {candidate.strip().removeprefix("W/") for candidate in if_none_match.split(",")}
    return "*" in candidates or etag in candidates


async def _snapshot_url(caller: SdkCaller, store: FlagStore, variant: SnapshotVariant) -> str | None:
    """The CDN URL of the key's current snapshot, when snapshots are published to a CDN.

    Args:
        caller: The verified SDK key.
        store: The flag store.
        variant: The snapshot variant the key reads.

    Returns:
        The URL, under the variant's snapshot token, or ``None`` without a CDN or a bucket.
    """
    cdn_url = get_settings().snapshot_cdn_url
    if cdn_url is None or not store.publisher.enabled:
        return None
    principal = caller.principal
    tokens = await store.snapshot_tokens(caller.ctx, principal.project_key, principal.environment_key)
    key = latest_key(
        caller.ctx.org_id, principal.project_key, principal.environment_key, variant, tokens.for_variant(variant)
    )
    return f"{cdn_url.rstrip('/')}/{key}"


Caller = Annotated[SdkCaller, Depends(sdk_caller)]
Server = Annotated[SdkCaller, Depends(server_caller)]
Evaluator = Annotated[FlagEvaluator, Depends(flag_evaluator)]
Meter = Annotated[EvaluationMeter, Depends(evaluation_meter)]

sdk_router = APIRouter(prefix="/v1")


@sdk_router.get(
    "/config",
    tags=["evaluation"],
    response_class=Response,
    responses={
        status.HTTP_200_OK: {
            "description": "The config snapshot of `spec/snapshot/schema.json`, with its ETag.",
            "content": {"application/json": {"schema": {"type": "object"}}},
        },
        status.HTTP_304_NOT_MODIFIED: {"description": "The snapshot matching `If-None-Match` is current."},
    },
)
async def get_config(caller: Caller, store: Store, if_none_match: Annotated[str | None, Header()] = None) -> Response:
    """Serve the SDK key's environment as a config snapshot for local evaluation.

    The ETag is the SHA-256 of the snapshot's canonical JSON, so it changes exactly when the
    config does. A poll whose ``If-None-Match`` names the current ETag gets ``304`` with no body.

    Args:
        caller: The verified SDK key.
        store: The flag store.
        if_none_match: The ETag the SDK holds, if any.

    Returns:
        The canonical JSON of the snapshot of ``spec/snapshot/schema.json``, or an empty
        ``304``: every live flag for a server key; only client-side flags and no segment
        member lists for a client key.
    """
    principal = caller.principal
    variant: SnapshotVariant = "server" if principal.kind == SERVER_KIND else "client"
    snapshot = await store.config_snapshot(caller.ctx, principal.project_key, principal.environment_key, variant)
    encoded = encode_snapshot(snapshot)
    headers = {"ETag": encoded.etag, "Cache-Control": CONFIG_CACHE_CONTROL}
    snapshot_url = await _snapshot_url(caller, store, variant)
    if snapshot_url is not None:
        headers[SNAPSHOT_URL_HEADER] = snapshot_url
    if _etag_matches(if_none_match, encoded.etag):
        return Response(status_code=status.HTTP_304_NOT_MODIFIED, headers=headers)
    return Response(content=encoded.body, media_type="application/json", headers=headers)


@sdk_router.post("/evaluate", tags=["evaluation"])
async def evaluate_flag(
    caller: Server, evaluator: Evaluator, meter: Meter, body: EvaluationRequest, background: BackgroundTasks
) -> Evaluation:
    """Evaluate one flag for one context in the server SDK key's environment.

    The result is the one a server SDK evaluating the environment's snapshot locally returns:
    the same engine runs on the same rendered config. Every result carries a reason; a
    malformed context or flag yields an ``ERROR`` result with an error code, not a failure.
    Every result, an ``ERROR`` one included, counts as one evaluation for the org.

    Args:
        caller: The verified server SDK key.
        evaluator: The flag evaluator.
        meter: Counts the evaluation for the org.
        body: The flag key and the evaluation context.
        background: Runs the flush of counted evaluations after the response, when one is due.

    Returns:
        The served value, variation index, reason, rule id, error code and unmet prerequisite.
    """
    principal = caller.principal
    result = await evaluator.evaluate(
        caller.ctx, principal.project_key, principal.environment_key, body.flag_key, body.context
    )
    meter.record(caller.ctx.org_id)
    background.add_task(meter.flush_if_due)
    return result
