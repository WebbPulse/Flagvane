"""The management API routes: projects, environments, flags, per-environment flag configuration and SDK keys.

Every route lives under ``/v1/orgs/{org_id}``. The router's org context dependency answers 404
for an org the caller is not a member of, and each route declares the org permission it needs.
"""

from collections.abc import Awaitable, Callable
from typing import Annotated, Final, Literal

from fastapi import APIRouter, Depends, Path, Query, Request, status
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, ConfigDict, Field
from webbpulse.billing.fastapi import BILLING_LAPSED_RESPONSES
from webbpulse.identity import DeviceGrantLiveness, DeviceGrantStore
from webbpulse.identity.claims import AuthorizerClaims
from webbpulse.identity.scopes import claims_or_api_key
from webbpulse.tenancy.core import OrgContext
from webbpulse.tenancy.fastapi import require_org_permission

from app.models import (
    KEY_PATTERN,
    SDK_KEY_ID_PATTERN,
    Environment,
    EnvironmentCreate,
    EnvironmentPage,
    EnvironmentUpdate,
    Flag,
    FlagCreate,
    FlagEnvironment,
    FlagEnvironmentUpdate,
    FlagPage,
    FlagUpdate,
    MintedSdkKey,
    Project,
    ProjectCreate,
    ProjectPage,
    ProjectUpdate,
    SdkKey,
    SdkKeyCreate,
    SdkKeyPage,
    VersionedChange,
)
from app.sdk_keys import SdkKeyService
from app.store import FlagStore, InvalidChangeError

PREFIX: Final = "/v1/orgs/{org_id}"
"""The path every management route lives under."""

STORE_STATE: Final = "flag_store"
"""The `app.state` attribute holding the `FlagStore`."""

SDK_KEYS_STATE: Final = "sdk_key_service"
"""The `app.state` attribute holding the `SdkKeyService`."""

CLAIMS_STATE: Final = "caller_claims"
"""The `app.state` attribute holding the dependency `caller_claims` delegates to."""

ClaimsDependency = Callable[[Request], Awaitable[AuthorizerClaims]]
"""A dependency answering a request's verified claims or raising a 401."""


def build_claims_dependency(device_grants: DeviceGrantStore | None) -> ClaimsDependency:
    """Build the dependency verifying a management request's caller.

    No key store is passed, so an SDK key presented here is refused with a 401: SDK keys read
    config and never reach the management API.

    Args:
        device_grants: The device grant store behind ``flagvane login`` tokens. With one, a
            device token is honoured only while its grant is live, so revoking a CLI session
            takes effect within seconds. ``None`` refuses every device token, which is right
            while device login is off.

    Returns:
        The dependency.
    """
    dependency: ClaimsDependency = claims_or_api_key(
        device_grants=DeviceGrantLiveness(device_grants) if device_grants is not None else None
    )
    return dependency


async def caller_claims(request: Request) -> AuthorizerClaims:
    """Answer the caller's verified claims, from the authorizer only; tests override it.

    Args:
        request: The incoming request, whose application holds the dependency `create_app`
            built for its device login switch.

    Returns:
        The verified claims.

    Raises:
        fastapi.HTTPException: A 401 when no authorizer verified the request, or when a device
            token's grant is revoked, expired or not accepted here.
    """
    dependency: ClaimsDependency | None = getattr(request.app.state, CLAIMS_STATE, None)
    if dependency is None:
        dependency = build_claims_dependency(None)
    return await dependency(request)


Reader = Annotated[OrgContext, Depends(require_org_permission("data:read"))]
Writer = Annotated[OrgContext, Depends(require_org_permission("data:write"))]
Revoker = Annotated[OrgContext, Depends(require_org_permission("data:write", allow_when_suspended=True))]
ProjectKey = Annotated[str, Path(pattern=KEY_PATTERN)]
EnvironmentKey = Annotated[str, Path(pattern=KEY_PATTERN)]
FlagKey = Annotated[str, Path(pattern=KEY_PATTERN)]
SdkKeyId = Annotated[str, Path(pattern=SDK_KEY_ID_PATTERN)]


class Paging(BaseModel):
    """The query parameters of a list route.

    Attributes:
        cursor: The ``cursor`` of the previous page, or ``None`` for the first page.
        limit: The most items to return, 1 to 100.
        include_archived: Whether archived items are listed too.
    """

    model_config = ConfigDict(extra="forbid")

    cursor: Annotated[str | None, Field(max_length=2048)] = None
    limit: Annotated[int, Field(ge=1, le=100)] = 50
    include_archived: bool = False


PagingQuery = Annotated[Paging, Query()]


class FlagPaging(Paging):
    """The query parameters of the flag list route.

    Attributes:
        archived: ``only`` to list archived flags and nothing else, whatever
            ``include_archived`` says.
    """

    archived: Literal["only"] | None = None


FlagPagingQuery = Annotated[FlagPaging, Query()]


def flag_store(request: Request) -> FlagStore:
    """Return the application's flag store.

    Args:
        request: The incoming request.

    Returns:
        The store held on ``app.state``.
    """
    store: FlagStore = getattr(request.app.state, STORE_STATE)
    return store


Store = Annotated[FlagStore, Depends(flag_store)]


def sdk_key_service(request: Request) -> SdkKeyService:
    """Return the application's SDK key service.

    Args:
        request: The incoming request.

    Returns:
        The service held on ``app.state``.
    """
    service: SdkKeyService = getattr(request.app.state, SDK_KEYS_STATE)
    return service


Keys = Annotated[SdkKeyService, Depends(sdk_key_service)]

router = APIRouter(prefix=PREFIX)


async def _checked[T](operation: Awaitable[T]) -> T:
    """Await a store call, rendering an inconsistent change as a request validation error.

    Args:
        operation: The store call.

    Returns:
        Its result.

    Raises:
        RequestValidationError: When the store refuses the change as inconsistent, with each
            problem located under the request body.
    """
    try:
        return await operation
    except InvalidChangeError as exc:
        raise RequestValidationError(
            [{"loc": ("body", *loc), "msg": message, "type": "value_error"} for loc, message in exc.problems]
        ) from exc


@router.post("/projects", status_code=status.HTTP_201_CREATED, responses=BILLING_LAPSED_RESPONSES, tags=["projects"])
async def create_project(ctx: Writer, store: Store, body: ProjectCreate) -> Project:
    """Create a project.

    Args:
        ctx: The caller's org context.
        store: The flag store.
        body: The project to create.

    Returns:
        The created project.
    """
    return await store.create_project(ctx, body)


@router.get("/projects", tags=["projects"])
async def list_projects(
    ctx: Reader,
    store: Store,
    paging: PagingQuery,
) -> ProjectPage:
    """List the org's projects, one page at a time.

    Args:
        ctx: The caller's org context.
        store: The flag store.
        paging: The cursor, page size and whether to include archived ones.

    Returns:
        One page of projects.
    """
    page = await store.list_projects(
        ctx, cursor=paging.cursor, limit=paging.limit, include_archived=paging.include_archived
    )
    return ProjectPage(items=list(page.items), cursor=page.cursor)


@router.get("/projects/{project_key}", tags=["projects"])
async def get_project(ctx: Reader, store: Store, project_key: ProjectKey) -> Project:
    """Read a project.

    Args:
        ctx: The caller's org context.
        store: The flag store.
        project_key: The project.

    Returns:
        The project.
    """
    return await store.get_project(ctx, project_key)


@router.patch("/projects/{project_key}", responses=BILLING_LAPSED_RESPONSES, tags=["projects"])
async def update_project(ctx: Writer, store: Store, project_key: ProjectKey, body: ProjectUpdate) -> Project:
    """Update a project's name or description.

    Args:
        ctx: The caller's org context.
        store: The flag store.
        project_key: The project.
        body: The update and the version it replaces.

    Returns:
        The updated project.
    """
    return await store.update_project(ctx, project_key, body)


@router.post("/projects/{project_key}/archive", responses=BILLING_LAPSED_RESPONSES, tags=["projects"])
async def archive_project(ctx: Writer, store: Store, project_key: ProjectKey, body: VersionedChange) -> Project:
    """Archive a project. Nothing under it changes until it is restored.

    Args:
        ctx: The caller's org context.
        store: The flag store.
        project_key: The project.
        body: The version it replaces.

    Returns:
        The archived project.
    """
    return await store.set_project_archived(ctx, project_key, body.version, archived=True)


@router.post("/projects/{project_key}/restore", responses=BILLING_LAPSED_RESPONSES, tags=["projects"])
async def restore_project(ctx: Writer, store: Store, project_key: ProjectKey, body: VersionedChange) -> Project:
    """Restore an archived project.

    Args:
        ctx: The caller's org context.
        store: The flag store.
        project_key: The project.
        body: The version it replaces.

    Returns:
        The restored project.
    """
    return await store.set_project_archived(ctx, project_key, body.version, archived=False)


@router.post(
    "/projects/{project_key}/environments",
    status_code=status.HTTP_201_CREATED,
    responses=BILLING_LAPSED_RESPONSES,
    tags=["environments"],
)
async def create_environment(
    ctx: Writer, store: Store, project_key: ProjectKey, body: EnvironmentCreate
) -> Environment:
    """Create an environment in a project.

    Args:
        ctx: The caller's org context.
        store: The flag store.
        project_key: The project.
        body: The environment to create.

    Returns:
        The created environment.
    """
    return await store.create_environment(ctx, project_key, body)


@router.get("/projects/{project_key}/environments", tags=["environments"])
async def list_environments(
    ctx: Reader,
    store: Store,
    project_key: ProjectKey,
    paging: PagingQuery,
) -> EnvironmentPage:
    """List a project's environments, one page at a time.

    Args:
        ctx: The caller's org context.
        store: The flag store.
        project_key: The project.
        paging: The cursor, page size and whether to include archived ones.

    Returns:
        One page of environments.
    """
    page = await store.list_environments(
        ctx, project_key, cursor=paging.cursor, limit=paging.limit, include_archived=paging.include_archived
    )
    return EnvironmentPage(items=list(page.items), cursor=page.cursor)


@router.get("/projects/{project_key}/environments/{environment_key}", tags=["environments"])
async def get_environment(
    ctx: Reader, store: Store, project_key: ProjectKey, environment_key: EnvironmentKey
) -> Environment:
    """Read an environment.

    Args:
        ctx: The caller's org context.
        store: The flag store.
        project_key: The project.
        environment_key: The environment.

    Returns:
        The environment.
    """
    return await store.get_environment(ctx, project_key, environment_key)


@router.patch(
    "/projects/{project_key}/environments/{environment_key}", responses=BILLING_LAPSED_RESPONSES, tags=["environments"]
)
async def update_environment(
    ctx: Writer,
    store: Store,
    project_key: ProjectKey,
    environment_key: EnvironmentKey,
    body: EnvironmentUpdate,
) -> Environment:
    """Update an environment's name or description.

    Args:
        ctx: The caller's org context.
        store: The flag store.
        project_key: The project.
        environment_key: The environment.
        body: The update and the version it replaces.

    Returns:
        The updated environment.
    """
    return await store.update_environment(ctx, project_key, environment_key, body)


@router.post(
    "/projects/{project_key}/environments/{environment_key}/archive",
    responses=BILLING_LAPSED_RESPONSES,
    tags=["environments"],
)
async def archive_environment(
    ctx: Writer,
    store: Store,
    project_key: ProjectKey,
    environment_key: EnvironmentKey,
    body: VersionedChange,
) -> Environment:
    """Archive an environment.

    Args:
        ctx: The caller's org context.
        store: The flag store.
        project_key: The project.
        environment_key: The environment.
        body: The version it replaces.

    Returns:
        The archived environment.
    """
    return await store.set_environment_archived(ctx, project_key, environment_key, body.version, archived=True)


@router.post(
    "/projects/{project_key}/environments/{environment_key}/restore",
    responses=BILLING_LAPSED_RESPONSES,
    tags=["environments"],
)
async def restore_environment(
    ctx: Writer,
    store: Store,
    project_key: ProjectKey,
    environment_key: EnvironmentKey,
    body: VersionedChange,
) -> Environment:
    """Restore an archived environment.

    Args:
        ctx: The caller's org context.
        store: The flag store.
        project_key: The project.
        environment_key: The environment.
        body: The version it replaces.

    Returns:
        The restored environment.
    """
    return await store.set_environment_archived(ctx, project_key, environment_key, body.version, archived=False)


@router.post(
    "/projects/{project_key}/flags",
    status_code=status.HTTP_201_CREATED,
    responses=BILLING_LAPSED_RESPONSES,
    tags=["flags"],
)
async def create_flag(ctx: Writer, store: Store, project_key: ProjectKey, body: FlagCreate) -> Flag:
    """Create a flag in a project. It starts off in every environment.

    Args:
        ctx: The caller's org context.
        store: The flag store.
        project_key: The project.
        body: The flag to create.

    Returns:
        The created flag.
    """
    return await store.create_flag(ctx, project_key, body)


@router.get("/projects/{project_key}/flags", tags=["flags"])
async def list_flags(
    ctx: Reader,
    store: Store,
    project_key: ProjectKey,
    paging: FlagPagingQuery,
) -> FlagPage:
    """List a project's flags, one page at a time.

    Args:
        ctx: The caller's org context.
        store: The flag store.
        project_key: The project.
        paging: The cursor, page size and whether to include archived ones or list only those.

    Returns:
        One page of flags.
    """
    if paging.archived == "only":
        archived = await store.list_archived_flags(ctx, project_key, cursor=paging.cursor, limit=paging.limit)
        return FlagPage(items=list(archived.items), cursor=archived.cursor)
    page = await store.list_flags(
        ctx, project_key, cursor=paging.cursor, limit=paging.limit, include_archived=paging.include_archived
    )
    return FlagPage(items=list(page.items), cursor=page.cursor)


@router.get("/projects/{project_key}/flags/{flag_key}", tags=["flags"])
async def get_flag(ctx: Reader, store: Store, project_key: ProjectKey, flag_key: FlagKey) -> Flag:
    """Read a flag.

    Args:
        ctx: The caller's org context.
        store: The flag store.
        project_key: The project.
        flag_key: The flag.

    Returns:
        The flag.
    """
    return await store.get_flag(ctx, project_key, flag_key)


@router.patch("/projects/{project_key}/flags/{flag_key}", responses=BILLING_LAPSED_RESPONSES, tags=["flags"])
async def update_flag(ctx: Writer, store: Store, project_key: ProjectKey, flag_key: FlagKey, body: FlagUpdate) -> Flag:
    """Update a flag's name, description, variations, defaults, client-side access or tags.

    Args:
        ctx: The caller's org context.
        store: The flag store.
        project_key: The project.
        flag_key: The flag.
        body: The update and the version it replaces.

    Returns:
        The updated flag.
    """
    return await _checked(store.update_flag(ctx, project_key, flag_key, body))


@router.post("/projects/{project_key}/flags/{flag_key}/archive", responses=BILLING_LAPSED_RESPONSES, tags=["flags"])
async def archive_flag(
    ctx: Writer, store: Store, project_key: ProjectKey, flag_key: FlagKey, body: VersionedChange
) -> Flag:
    """Archive a flag.

    Args:
        ctx: The caller's org context.
        store: The flag store.
        project_key: The project.
        flag_key: The flag.
        body: The version it replaces.

    Returns:
        The archived flag.
    """
    return await store.set_flag_archived(ctx, project_key, flag_key, body.version, archived=True)


@router.post("/projects/{project_key}/flags/{flag_key}/restore", responses=BILLING_LAPSED_RESPONSES, tags=["flags"])
async def restore_flag(
    ctx: Writer, store: Store, project_key: ProjectKey, flag_key: FlagKey, body: VersionedChange
) -> Flag:
    """Restore an archived flag.

    Args:
        ctx: The caller's org context.
        store: The flag store.
        project_key: The project.
        flag_key: The flag.
        body: The version it replaces.

    Returns:
        The restored flag.
    """
    return await store.set_flag_archived(ctx, project_key, flag_key, body.version, archived=False)


@router.get("/projects/{project_key}/flags/{flag_key}/environments/{environment_key}", tags=["flags"])
async def get_flag_environment(
    ctx: Reader,
    store: Store,
    project_key: ProjectKey,
    flag_key: FlagKey,
    environment_key: EnvironmentKey,
) -> FlagEnvironment:
    """Read a flag's on state and targeting in one environment.

    Args:
        ctx: The caller's org context.
        store: The flag store.
        project_key: The project.
        flag_key: The flag.
        environment_key: The environment.

    Returns:
        The configuration; version 0 when it was never saved.
    """
    return await store.get_flag_environment(ctx, project_key, flag_key, environment_key)


@router.put(
    "/projects/{project_key}/flags/{flag_key}/environments/{environment_key}",
    responses=BILLING_LAPSED_RESPONSES,
    tags=["flags"],
)
async def put_flag_environment(  # noqa: PLR0913, PLR0917
    ctx: Writer,
    store: Store,
    project_key: ProjectKey,
    flag_key: FlagKey,
    environment_key: EnvironmentKey,
    body: FlagEnvironmentUpdate,
) -> FlagEnvironment:
    """Replace a flag's on state and targeting in one environment.

    Args:
        ctx: The caller's org context.
        store: The flag store.
        project_key: The project.
        flag_key: The flag.
        environment_key: The environment.
        body: The configuration and the version it replaces.

    Returns:
        The configuration as saved.
    """
    return await _checked(store.put_flag_environment(ctx, project_key, flag_key, environment_key, body))


SDK_KEYS_PATH: Final = "/projects/{project_key}/environments/{environment_key}/sdk-keys"
"""The collection of one environment's SDK keys."""


class SdkKeyPaging(BaseModel):
    """The query parameters of the SDK key list route.

    Attributes:
        cursor: The ``cursor`` of the previous page, or ``None`` for the first page.
        limit: The most keys to return, 1 to 100.
    """

    model_config = ConfigDict(extra="forbid")

    cursor: Annotated[str | None, Field(pattern=SDK_KEY_ID_PATTERN)] = None
    limit: Annotated[int, Field(ge=1, le=100)] = 50


@router.post(SDK_KEYS_PATH, status_code=status.HTTP_201_CREATED, responses=BILLING_LAPSED_RESPONSES, tags=["sdk-keys"])
async def mint_sdk_key(
    ctx: Writer, keys: Keys, project_key: ProjectKey, environment_key: EnvironmentKey, body: SdkKeyCreate
) -> MintedSdkKey:
    """Mint a server or client SDK key for a live environment.

    The response is the only place the key's secret ever appears: only its hash is stored. An
    environment holds a capped number of unrevoked keys; minting past the cap is a 422.

    Args:
        ctx: The caller's org context.
        keys: The SDK key service.
        project_key: The project.
        environment_key: The environment.
        body: The key's kind and name.

    Returns:
        The minted key with its secret.
    """
    return await _checked(keys.mint_key(ctx, project_key, environment_key, body))


@router.get(SDK_KEYS_PATH, tags=["sdk-keys"])
async def list_sdk_keys(
    ctx: Reader,
    keys: Keys,
    project_key: ProjectKey,
    environment_key: EnvironmentKey,
    paging: Annotated[SdkKeyPaging, Query()],
) -> SdkKeyPage:
    """List one page of an environment's SDK keys, revoked ones included, without their secrets.

    Args:
        ctx: The caller's org context.
        keys: The SDK key service.
        project_key: The project.
        environment_key: The environment.
        paging: The cursor and page size.

    Returns:
        The page of keys, oldest first, and the cursor for the next one.
    """
    return await keys.list_keys(ctx, project_key, environment_key, cursor=paging.cursor, limit=paging.limit)


@router.post(SDK_KEYS_PATH + "/{key_id}/revoke", tags=["sdk-keys"])
async def revoke_sdk_key(
    ctx: Revoker, keys: Keys, project_key: ProjectKey, environment_key: EnvironmentKey, key_id: SdkKeyId
) -> SdkKey:
    """Revoke an SDK key at once. Revoking a revoked key changes nothing.

    A suspended or lapsed org can still revoke: revoking a leaked key is a security action, so
    neither the suspension nor `require_writable` refuses it. The role must still grant
    ``data:write``.

    Args:
        ctx: The caller's org context.
        keys: The SDK key service.
        project_key: The project.
        environment_key: The environment.
        key_id: The key's id.

    Returns:
        The key as it now stands.
    """
    return await keys.revoke_key(ctx, project_key, environment_key, key_id)
