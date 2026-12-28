"""Rate limits on the SDK routes, so one caller cannot spend the API's budget for every tenant.

Three limits share the ``rate-limits`` table through `webbpulse.ratelimit.TieredRateLimiter`:

- A verified SDK key is counted per key hash: ``GET /v1/config`` against `CONFIG_QUOTA` and
  ``POST /v1/evaluate`` against `EVALUATE_QUOTA`, so one tenant's busy key never spends
  another's.
- A verified server key's ``POST /v1/evaluate`` is also counted per org against
  `ORG_EVALUATE_QUOTA`, across all of the org's server keys, so every org keeps a fair share of
  the route. A client key may not evaluate, so it never spends its org's share.
- A failed authentication is counted per client IP, IPv6 grouped by its /64, against
  `FAILED_AUTH_QUOTA`. Once an address is refused, this container refuses it from memory until
  the window ends, before any DynamoDB key lookup. The shared layer has no limiter that counts
  only failures and refuses before the costly check, so that block list is local (PLAT-889).

When the table cannot be counted in, the limits differ. The per-key and per-org limits fail open:
they are plan quotas, and refusing on a fault would turn it into a flag outage for every customer.
The failed-authentication limit has its own limiter, which fails closed: only a caller that already
failed to authenticate reaches it. That refusal lasts one request and adds no address to the block
list, so a valid key from the same address is still served.

Every refusal is a 429 carrying ``Retry-After`` and the RateLimit headers. The limits follow
`BaseServiceSettings.rate_limiting_enabled`, so local and staging run unlimited.
"""

import asyncio
import math
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from typing import Final

from fastapi import HTTPException, Request, status
from webbpulse.identity.api_keys import hash_key
from webbpulse.messages import rate_limited
from webbpulse.ratelimit import (
    PlanLimits,
    Quota,
    RateLimitDecision,
    RateLimitSubject,
    ScopeLimits,
    TieredLimits,
    TieredRateLimiter,
    identity_from_ip_prefix,
    rate_limit_headers,
)

from app.config import Settings
from app.sdk_keys import SERVER_KIND, SdkPrincipal

SDK_RATE_LIMITS_STATE: Final = "sdk_rate_limits"
"""The `app.state` attribute holding the `SdkRateLimits`."""

SDK_PLAN: Final = "default"
"""The plan every SDK key is limited under until limits are tiered by billing plan."""

CONFIG_QUOTA: Final = Quota(per_minute=1200)
"""Config reads one SDK key may make a minute: a fleet of 600 instances polling every 30 seconds."""

EVALUATE_QUOTA: Final = Quota(per_minute=1200)
"""Server-side evaluations one SDK key may make a minute: a fifth of the route's gateway throttle."""

ORG_EVALUATE_QUOTA: Final = Quota(per_minute=1800)
"""Server-side evaluations one org may make a minute across its keys: 30% of the route's gateway throttle."""

FAILED_AUTH_QUOTA: Final = Quota(per_minute=60)
"""Failed SDK authentications one client address may make a minute before it is refused."""

FAILED_AUTH_SCOPE: Final = "sdk-auth-failure"
"""The counter scope failed authentications are counted under."""

NAMESPACE: Final = "sdk"
"""The rate-limits table namespace of the SDK route counters."""

BLOCKED_ADDRESSES: Final = 4096
"""How many refused client addresses one container remembers."""

_MINUTE_SECONDS: Final = 60


def _no_subject(_request: Request) -> None:
    """Resolve no subject: the SDK routes count a key only after verifying it, never from the middleware.

    Args:
        _request: The incoming request.
    """


def sdk_tiers(
    config: Quota = CONFIG_QUOTA, evaluate: Quota = EVALUATE_QUOTA, org_evaluate: Quota = ORG_EVALUATE_QUOTA
) -> TieredLimits:
    """The per-key and per-org limits of the SDK routes.

    Args:
        config: The per-key quota of ``GET /v1/config``, a read.
        evaluate: The per-key quota of ``POST /v1/evaluate``, a write.
        org_evaluate: The quota of ``POST /v1/evaluate`` one org's server keys share.

    Returns:
        One plan limiting each key's reads and writes on separate counters, and each org's writes.
    """
    return TieredLimits(
        resolver=_no_subject,
        plans={
            SDK_PLAN: PlanLimits(token=ScopeLimits(read=config, write=evaluate), tenant=ScopeLimits(write=org_evaluate))
        },
        default_plan=SDK_PLAN,
    )


def _too_many_requests(decision: RateLimitDecision) -> HTTPException:
    """The 429 for a refused request.

    Args:
        decision: The refusing decision.

    Returns:
        The exception, with ``Retry-After`` and the RateLimit headers.
    """
    return HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        detail={"message": rate_limited(retry_after=decision.reset_after), "error_code": "rate_limited"},
        headers={**rate_limit_headers(decision), "Retry-After": str(decision.reset_after)},
    )


@dataclass(frozen=True, slots=True)
class _Block:
    """A client address refused until a moment.

    Attributes:
        until: The epoch second the refusal ends.
        limit: The quota that refused it.
    """

    until: float
    limit: int


class SdkRateLimits:
    """The SDK routes' per-key, per-org and failed-authentication limits."""

    def __init__(
        self,
        limiter: TieredRateLimiter,
        failure_limiter: TieredRateLimiter,
        *,
        enabled: bool,
        failed_auth: Quota = FAILED_AUTH_QUOTA,
        clock: Callable[[], float] = time.time,
    ) -> None:
        """Build the limits over their two limiters.

        Args:
            limiter: Counts keys and orgs in the rate-limits table.
            failure_limiter: Counts failed authentications in the rate-limits table.
            enabled: Whether anything is limited; off, every check allows.
            failed_auth: The per-address quota of failed authentications.
            clock: The current epoch time.
        """
        self._limiter = limiter
        self._failure_limiter = failure_limiter
        self._enabled = enabled
        self._failed_auth = failed_auth
        self._clock = clock
        self._blocked: OrderedDict[str, _Block] = OrderedDict()

    @property
    def enabled(self) -> bool:
        """Whether anything is limited."""
        return self._enabled

    @classmethod
    def from_settings(cls, settings: Settings) -> "SdkRateLimits":
        """Build the limits over the configured rate-limits table.

        Args:
            settings: The service settings.

        Returns:
            The limits, enabled where the environment rate limits. Keys and orgs fail open, and
            failed authentications fail closed.
        """
        tiers = sdk_tiers()
        limiter = TieredRateLimiter(
            tiers, namespace=NAMESPACE, logical_name=settings.rate_limits_table, prefix="", on_error="open"
        )
        failure_limiter = TieredRateLimiter(
            tiers, namespace=NAMESPACE, logical_name=settings.rate_limits_table, prefix="", on_error="closed"
        )
        return cls(limiter, failure_limiter, enabled=settings.rate_limiting_enabled)

    def guard_address(self, request: Request) -> None:
        """Refuse an address this container saw spend its failed authentications, before any lookup.

        Args:
            request: The incoming request.

        Raises:
            HTTPException: 429 while the address is refused.
        """
        if not self._enabled:
            return
        address = identity_from_ip_prefix(request)
        block = self._blocked.get(address)
        if block is None:
            return
        now = self._clock()
        if block.until <= now:
            del self._blocked[address]
            return
        raise _too_many_requests(
            RateLimitDecision(
                allowed=False,
                limit=block.limit,
                remaining=0,
                reset_after=max(math.ceil(block.until - now), 0),
                window_seconds=_MINUTE_SECONDS,
                limit_name=f"{FAILED_AUTH_SCOPE}-all",
            )
        )

    async def record_failure(self, request: Request) -> None:
        """Count one failed authentication against the client's address.

        Args:
            request: The incoming request.

        Raises:
            HTTPException: 429 when the address has spent its failed authentications, which also
                refuses it from memory until the window ends, or when the failure cannot be
                counted, which refuses this request alone.
        """
        if not self._enabled:
            return
        address = identity_from_ip_prefix(request)
        decision = await asyncio.to_thread(
            self._failure_limiter.check_key, FAILED_AUTH_SCOPE, address, self._failed_auth
        )
        if decision.allowed:
            return
        if decision.failed_closed:
            raise _too_many_requests(decision)
        self._blocked[address] = _Block(until=self._clock() + decision.reset_after, limit=decision.limit)
        self._blocked.move_to_end(address)
        while len(self._blocked) > BLOCKED_ADDRESSES:
            self._blocked.popitem(last=False)
        raise _too_many_requests(decision)

    async def check_key(self, secret: str, principal: SdkPrincipal, method: str) -> None:
        """Count one request against a verified SDK key and, for a server key, its org.

        Args:
            secret: The verified key, which is counted by its hash and never stored.
            principal: What the key authenticates as, which names the org.
            method: The request method, which picks the read or the write quota.

        Raises:
            HTTPException: 429 when the key or its org has spent its quota for the route.
        """
        if not self._enabled:
            return
        tenant = principal.org_id if principal.kind == SERVER_KIND else None
        subject = RateLimitSubject(plan=SDK_PLAN, tenant=tenant, token=hash_key(secret))
        decision = await asyncio.to_thread(self._limiter.check_subject, subject, method)
        if decision is not None and not decision.allowed:
            raise _too_many_requests(decision)


def sdk_rate_limits(request: Request) -> SdkRateLimits:
    """Return the application's SDK rate limits.

    Args:
        request: The incoming request.

    Returns:
        The limits held on ``app.state``.
    """
    limits: SdkRateLimits = getattr(request.app.state, SDK_RATE_LIMITS_STATE)
    return limits
