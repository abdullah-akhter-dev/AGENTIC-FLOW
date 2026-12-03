import asyncio
import math
import time
from dataclasses import dataclass
from enum import StrEnum

from fastapi import HTTPException, status


class RateLimitBucketScope(StrEnum):
    PUBLIC_WIDGET_IP = "public_widget_ip"
    PUBLIC_WIDGET_TENANT = "public_widget_tenant"
    TENANT_API = "tenant_api"
    LLM_BURST = "llm_burst"


@dataclass(frozen=True)
class RateLimitPolicy:
    capacity: float
    refill_per_second: float


@dataclass
class _TokenBucketState:
    tokens: float
    last_refill_epoch: float


DEFAULT_RATE_LIMIT_POLICIES: dict[RateLimitBucketScope, RateLimitPolicy] = {
    RateLimitBucketScope.PUBLIC_WIDGET_IP: RateLimitPolicy(capacity=20.0, refill_per_second=0.5),
    RateLimitBucketScope.PUBLIC_WIDGET_TENANT: RateLimitPolicy(capacity=120.0, refill_per_second=4.0),
    RateLimitBucketScope.TENANT_API: RateLimitPolicy(capacity=180.0, refill_per_second=6.0),
    RateLimitBucketScope.LLM_BURST: RateLimitPolicy(capacity=30.0, refill_per_second=1.0),
}


class InMemoryTokenBucketLimiter:
    def __init__(
        self,
        policies: dict[RateLimitBucketScope, RateLimitPolicy] | None = None,
        max_keys: int = 10_000,
    ) -> None:
        self._policies = policies or DEFAULT_RATE_LIMIT_POLICIES
        self._max_keys = max_keys
        self._buckets: dict[str, _TokenBucketState] = {}
        self._lock = asyncio.Lock()

    def _evict_oldest_if_needed(self) -> None:
        if len(self._buckets) < self._max_keys:
            return
        oldest_key = min(
            self._buckets.keys(),
            key=lambda key: self._buckets[key].last_refill_epoch,
        )
        del self._buckets[oldest_key]

    async def allow_request(
        self,
        scope: RateLimitBucketScope,
        key: str,
        cost: float = 1.0,
        now_epoch: float | None = None,
    ) -> tuple[bool, int]:
        if cost <= 0.0:
            raise ValueError("cost must be positive")

        normalized_key = key.strip()
        if not normalized_key:
            raise ValueError("rate limit key must not be empty")

        policy = self._policies[scope]
        ts = time.monotonic() if now_epoch is None else now_epoch
        bucket_key = f"{scope.value}:{normalized_key}"

        async with self._lock:
            state = self._buckets.get(bucket_key)
            if state is None:
                self._evict_oldest_if_needed()
                state = _TokenBucketState(tokens=policy.capacity, last_refill_epoch=ts)
                self._buckets[bucket_key] = state

            elapsed = max(0.0, ts - state.last_refill_epoch)
            state.tokens = min(policy.capacity, state.tokens + elapsed * policy.refill_per_second)
            state.last_refill_epoch = ts

            if state.tokens >= cost:
                state.tokens -= cost
                return True, 0

            deficit = cost - state.tokens
            retry_after_seconds = max(1, math.ceil(deficit / policy.refill_per_second))
            return False, retry_after_seconds


_default_limiter = InMemoryTokenBucketLimiter()


def get_rate_limiter() -> InMemoryTokenBucketLimiter:
    return _default_limiter


async def enforce_rate_limit(
    scope: RateLimitBucketScope,
    key: str,
    cost: float = 1.0,
    limiter: InMemoryTokenBucketLimiter | None = None,
) -> None:
    active_limiter = limiter or _default_limiter
    allowed, retry_after = await active_limiter.allow_request(scope=scope, key=key, cost=cost)
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit exceeded",
            headers={"Retry-After": str(retry_after)},
        )