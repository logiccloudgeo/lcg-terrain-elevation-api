"""Per-client rate limits for the elevation routes."""

from __future__ import annotations

import ipaddress
import math
import time
from collections import OrderedDict
from collections.abc import Callable, Mapping, Sequence

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app.client_address import client_address, is_in_networks, rate_limit_key

MAX_TRACKED_CLIENTS = 10_000
SECONDS_PER_MINUTE = 60.0


class RateLimiter:
    """Token buckets that allow a burst of one minute's requests per client."""

    def __init__(self, per_minute: int, clock: Callable[[], float] = time.monotonic) -> None:
        self.per_minute = per_minute
        self._clock = clock
        self._buckets: OrderedDict[str, tuple[float, float]] = OrderedDict()

    def retry_after(self, key: str) -> int:
        now = self._clock()
        refill_rate = self.per_minute / SECONDS_PER_MINUTE
        tokens, updated = self._buckets.pop(key, (float(self.per_minute), now))
        tokens = min(float(self.per_minute), tokens + (now - updated) * refill_rate)
        allowed = tokens >= 1.0
        self._buckets[key] = (tokens - 1.0 if allowed else tokens, now)
        if len(self._buckets) > MAX_TRACKED_CLIENTS:
            self._buckets.popitem(last=False)
        return 0 if allowed else math.ceil((1.0 - tokens) / refill_rate)

    def reset(self) -> None:
        self._buckets.clear()


class RateLimitMiddleware:
    """Reject clients that exceed the limit for a route before reading the body."""

    def __init__(
        self,
        app: ASGIApp,
        limiters: Mapping[str, RateLimiter],
        trusted_proxy_count: int,
        service_limiter: RateLimiter,
        service_networks: Sequence[ipaddress.IPv4Network | ipaddress.IPv6Network] = (),
    ) -> None:
        self.app = app
        self.limiters = limiters
        self.trusted_proxy_count = trusted_proxy_count
        self.service_limiter = service_limiter
        self.service_networks = service_networks

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        limiter = self.limiters.get(scope["path"]) if scope["type"] == "http" else None
        if limiter is None:
            await self.app(scope, receive, send)
            return

        address = client_address(scope, self.trusted_proxy_count)
        if is_in_networks(address, self.service_networks):
            limiter = self.service_limiter
        retry_after = limiter.retry_after(rate_limit_key(address))
        if not retry_after:
            await self.app(scope, receive, send)
            return

        response = JSONResponse(
            status_code=429,
            headers={"Retry-After": str(retry_after)},
            content={
                "detail": {
                    "code": "rate_limited",
                    "message": f"too many requests; retry in {retry_after} seconds",
                    "maximum_per_minute": limiter.per_minute,
                }
            },
        )
        await response(scope, receive, send)
