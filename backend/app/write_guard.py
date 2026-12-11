"""The billing write guard: a lapsed org's management API turns read-only while evaluation keeps serving.

`management_context_dependency` resolves the request's `OrgContext` exactly as the shared
`org_context_dependency` does, then refuses a write (any method outside ``SAFE_METHODS``) with
402 ``billing_lapsed`` when the org's entitlement state is ``lapsed``. ``grace`` and ``entitled``
orgs keep writing, and a never-subscribed org falls back to the free plan, which is entitled.
Reads never touch billing state.

The webhook suspends a lapsed org, and the shared dependency refuses a suspended org's writes
with 403 ``org_suspended`` before any later guard runs, so that refusal is translated to
``billing_lapsed`` when the org's entitlement has lapsed. A ``past_due`` subscription running
past its grace period fires no webhook and leaves the org active, which is why the guard reads
the entitlement itself rather than relying on the suspension.

A write the shared dependency lets through a suspension is let through a lapse too: a route
declared with ``require_org_permission(..., allow_when_suspended=True)``, such as revoking a
leaked SDK key, is a security action rather than a management write, so `allows_suspended_write`
exempts it here as well.

Only the management router takes this dependency. The SDK snapshot and evaluation routes and
the management evaluate route never read it, so a lapsed org's flags keep serving. PLAT-568
tracks hoisting this guard into ``webbpulse.billing.fastapi``.
"""

from collections.abc import Awaitable, Callable
from http import HTTPStatus
from typing import Annotated, Any, Final

from fastapi import Depends, HTTPException, Request
from webbpulse.billing.fastapi import EntitlementSource
from webbpulse.http import ErrorResponse
from webbpulse.identity.claims import AuthorizerClaims
from webbpulse.tenancy.core import OrgContext, OrgDirectory, OrgId, parse_org_id
from webbpulse.tenancy.fastapi import (
    ORG_SUSPENDED_ERROR_CODE,
    SAFE_METHODS,
    allows_suspended_write,
    org_context_dependency,
)

BILLING_LAPSED_ERROR_CODE: Final = "billing_lapsed"
"""The ``error_code`` of a management write refused because the org's subscription lapsed."""

BILLING_LAPSED_MESSAGE: Final = (
    "The org's subscription has lapsed, so its configuration is read-only. "
    "Update billing to make changes; flag evaluation keeps serving the last configuration."
)
"""The message a refused write carries."""

BILLING_LAPSED_RESPONSES: Final[dict[int | str, dict[str, Any]]] = {
    HTTPStatus.PAYMENT_REQUIRED.value: {
        "model": ErrorResponse,
        "description": (
            f"`{BILLING_LAPSED_ERROR_CODE}`: the org's subscription lapsed, so management writes are "
            "refused until billing is fixed. Evaluation is unaffected."
        ),
    },
}
"""The OpenAPI ``responses`` entry every guarded write route declares."""

ORG_ID_PARAM: Final = "org_id"
"""The path parameter naming the org."""


def billing_lapsed() -> HTTPException:
    """Build the refusal for a write to a lapsed org.

    Returns:
        A 402 carrying ``billing_lapsed``.
    """
    return HTTPException(
        status_code=HTTPStatus.PAYMENT_REQUIRED,
        detail={"message": BILLING_LAPSED_MESSAGE, "error_code": BILLING_LAPSED_ERROR_CODE},
    )


async def is_lapsed(source: EntitlementSource, org_id: OrgId) -> bool:
    """Whether the org's entitlement state is ``lapsed``.

    Args:
        source: Where the org's entitlements are read.
        org_id: The org.

    Returns:
        True only for ``lapsed``; ``entitled``, ``grace`` and ``none`` are False.
    """
    granted = await source.entitlements(org_id)
    return granted.state == "lapsed"


def _refused_as_suspended(exc: HTTPException) -> bool:
    """Whether the shared org context refused the request because the org is suspended.

    Args:
        exc: The refusal.

    Returns:
        True when its detail carries ``org_suspended``.
    """
    detail: object = exc.detail
    return isinstance(detail, dict) and detail.get("error_code") == ORG_SUSPENDED_ERROR_CODE


def management_context_dependency(
    directory: OrgDirectory,
    source: EntitlementSource,
    *,
    claims_dependency: Callable[..., Awaitable[AuthorizerClaims]],
) -> Callable[..., Awaitable[OrgContext]]:
    """Build the org context dependency for the management routes, refusing a lapsed org's writes.

    Args:
        directory: The org directory.
        source: Where the org's entitlements are read.
        claims_dependency: The dependency producing the caller's verified claims.

    Returns:
        An ``async def`` dependency returning the `OrgContext`, and storing it on the request as
        the shared dependency does, or raising 402 ``billing_lapsed`` for a write to a lapsed org
        that `allows_suspended_write` does not exempt.
    """
    shared = org_context_dependency(directory, claims_dependency=claims_dependency)

    async def dependency(
        request: Request,
        claims: Annotated[AuthorizerClaims, Depends(claims_dependency)],
    ) -> OrgContext:
        """Resolve the org context, refusing a write to a lapsed org with 402 ``billing_lapsed``."""
        try:
            ctx = await shared(request, claims)
        except HTTPException as exc:
            if _refused_as_suspended(exc) and await is_lapsed(source, parse_org_id(request.path_params[ORG_ID_PARAM])):
                raise billing_lapsed() from exc
            raise
        if (
            request.method.upper() not in SAFE_METHODS
            and not allows_suspended_write(request.scope.get("route"), ctx.role)
            and await is_lapsed(source, ctx.org_id)
        ):
            raise billing_lapsed()
        return ctx

    dependency.__name__ = "management_org_context"
    return dependency
