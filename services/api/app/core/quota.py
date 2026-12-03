from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import date
from uuid import UUID

from psycopg import Error as PsycopgError
from psycopg.rows import DictRow
from psycopg_pool import AsyncConnectionPool
from pydantic import BaseModel, ConfigDict, Field

from app.core.db import DatabaseOperationError, with_tenant_tx
from psycopg import AsyncConnection


class QuotaExceededError(Exception):
    def __init__(self, tenant_id: UUID, period_start: date, requested_tokens: int) -> None:
        self.tenant_id = tenant_id
        self.period_start = period_start
        self.requested_tokens = requested_tokens
        super().__init__(
            f"Token quota exceeded for tenant={tenant_id} period={period_start} requested={requested_tokens}"
        )


class TokenReservation(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    tenant_id: UUID
    period_start: date
    estimated_tokens_reserved: int = Field(gt=0)
    new_reserved_total: int = Field(ge=0)


@dataclass(frozen=True)
class QuotaReconciliationResult:
    tenant_id: UUID
    period_start: date
    released_reserved_tokens: int
    consumed_tokens_added: int
    total_consumed_tokens: int


async def reserve_tokens(
    pool: AsyncConnectionPool[AsyncConnection[DictRow]],
    tenant_id: UUID,
    period_start: date,
    estimated_tokens: int,
    max_estimated_tokens: int,
) -> TokenReservation:
    if estimated_tokens <= 0:
        raise ValueError("estimated_tokens must be greater than 0")
    if estimated_tokens > max_estimated_tokens:
        raise ValueError("estimated_tokens exceeds per-request maximum")

    sql = """
        UPDATE tenant_usage_quotas
        SET reserved_tokens = reserved_tokens + %s,
            updated_at = NOW()
        WHERE tenant_id = %s
          AND period_start = %s
          AND (reserved_tokens + %s) <= hard_limit_tokens
        RETURNING reserved_tokens;
    """
    try:
        async with with_tenant_tx(pool, tenant_id) as conn:
            # Atomic conditional update prevents concurrent requests from over-committing
            # token budget between check and LLM execution (zero TOCTOU).
            cursor = await conn.execute(
                sql,
                (estimated_tokens, str(tenant_id), period_start, estimated_tokens),
            )
            row = await cursor.fetchone()
    except PsycopgError as exc:
        raise DatabaseOperationError("Failed to reserve tenant tokens") from exc

    if row is None:
        raise QuotaExceededError(tenant_id, period_start, estimated_tokens)

    return TokenReservation(
        tenant_id=tenant_id,
        period_start=period_start,
        estimated_tokens_reserved=estimated_tokens,
        new_reserved_total=int(row["reserved_tokens"]),
    )


async def reconcile_tokens(
    pool: AsyncConnectionPool[AsyncConnection[DictRow]],
    reservation: TokenReservation,
    actual_tokens_consumed: int,
) -> QuotaReconciliationResult:
    if actual_tokens_consumed < 0:
        raise ValueError("actual_tokens_consumed must be non-negative")

    sql = """
        UPDATE tenant_usage_quotas
        SET reserved_tokens = GREATEST(0, reserved_tokens - %s),
            consumed_tokens = consumed_tokens + %s,
            updated_at = NOW()
        WHERE tenant_id = %s
          AND period_start = %s
        RETURNING consumed_tokens;
    """
    try:
        async with with_tenant_tx(pool, reservation.tenant_id) as conn:
            cursor = await conn.execute(
                sql,
                (
                    reservation.estimated_tokens_reserved,
                    actual_tokens_consumed,
                    str(reservation.tenant_id),
                    reservation.period_start,
                ),
            )
            row = await cursor.fetchone()
    except PsycopgError as exc:
        raise DatabaseOperationError("Failed to reconcile tenant tokens") from exc

    if row is None:
        raise DatabaseOperationError(
            f"Missing quota row during reconciliation for tenant={reservation.tenant_id} period={reservation.period_start}"
        )

    return QuotaReconciliationResult(
        tenant_id=reservation.tenant_id,
        period_start=reservation.period_start,
        released_reserved_tokens=reservation.estimated_tokens_reserved,
        consumed_tokens_added=actual_tokens_consumed,
        total_consumed_tokens=int(row["consumed_tokens"]),
    )


@asynccontextmanager
async def token_quota_lease(
    pool: AsyncConnectionPool[AsyncConnection[DictRow]],
    tenant_id: UUID,
    period_start: date,
    estimated_tokens: int,
    max_estimated_tokens: int,
) -> AsyncIterator[list[int]]:
    reservation = await reserve_tokens(
        pool=pool,
        tenant_id=tenant_id,
        period_start=period_start,
        estimated_tokens=estimated_tokens,
        max_estimated_tokens=max_estimated_tokens,
    )
    actual_usage_holder: list[int] = [0]
    try:
        yield actual_usage_holder
    finally:
        # Always release reserved tokens and record usage (0 on failure) so a
        # failed or timed-out LLM call never permanently locks quota capacity.
        await reconcile_tokens(
            pool=pool,
            reservation=reservation,
            actual_tokens_consumed=actual_usage_holder[0],
        )