import asyncio
import json
import random
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta, timezone
from enum import StrEnum
from uuid import UUID

from psycopg import Error as PsycopgError
from psycopg.rows import DictRow
from psycopg_pool import AsyncConnectionPool
from pydantic import BaseModel, ConfigDict, Field

from app.core.config import Settings
from app.core.db import DatabaseOperationError, with_system_tx, with_tenant_tx
from app.modules.leads.state_machine import LeadState, TERMINAL_OR_SUPPRESSED_STATES
from psycopg import AsyncConnection


class OutboxJobType(StrEnum):
    SEND_FOLLOWUP = "SEND_FOLLOWUP"
    SCORE_LEAD = "SCORE_LEAD"
    DRAFT_KB = "DRAFT_KB"


class ClaimedOutboxJob(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    id: UUID
    tenant_id: UUID
    job_type: OutboxJobType
    idempotency_key: str
    payload: dict[str, object]
    attempts: int = Field(ge=1)
    max_attempts: int = Field(ge=1)


DispatchHandler = Callable[[ClaimedOutboxJob], Awaitable[None]]


async def claim_outbox_batch(
    pool: AsyncConnectionPool[AsyncConnection[DictRow]],
    worker_id: str,
    lease_seconds: int = 120,
    batch_size: int = 16,
) -> list[ClaimedOutboxJob]:
    if not worker_id.strip():
        raise ValueError("worker_id must not be empty")
    if lease_seconds <= 0 or batch_size <= 0:
        raise ValueError("lease_seconds and batch_size must be positive")

    sql = """
        WITH candidate AS (
            SELECT id
            FROM job_outbox
            WHERE (status = 'PENDING' AND run_after <= NOW())
               OR (status = 'PROCESSING' AND lease_expires_at IS NOT NULL AND lease_expires_at <= NOW())
            ORDER BY run_after ASC, created_at ASC
            LIMIT %s
            FOR UPDATE SKIP LOCKED
        )
        UPDATE job_outbox AS j
        SET status = 'PROCESSING',
            attempts = j.attempts + 1,
            locked_by = %s,
            locked_at = NOW(),
            lease_expires_at = NOW() + (%s * INTERVAL '1 second'),
            last_error = NULL
        FROM candidate
        WHERE j.id = candidate.id
        RETURNING j.id, j.tenant_id, j.job_type, j.idempotency_key, j.payload_json, j.attempts, j.max_attempts;
    """
    try:
        async with with_system_tx(pool) as conn:
            cursor = await conn.execute(sql, (batch_size, worker_id, lease_seconds))
            rows = await cursor.fetchall()
    except PsycopgError as exc:
        raise DatabaseOperationError("Failed to claim outbox batch") from exc

    claimed: list[ClaimedOutboxJob] = []
    for row in rows:
        raw_payload = row["payload_json"]
        payload_dict = (
            raw_payload if isinstance(raw_payload, dict) else json.loads(str(raw_payload))
        )
        claimed.append(
            ClaimedOutboxJob(
                id=UUID(str(row["id"])),
                tenant_id=UUID(str(row["tenant_id"])),
                job_type=OutboxJobType(str(row["job_type"])),
                idempotency_key=str(row["idempotency_key"]),
                payload=dict(payload_dict),
                attempts=int(row["attempts"]),
                max_attempts=int(row["max_attempts"]),
            )
        )
    return claimed


async def _is_lead_suppressed_or_closed(
    pool: AsyncConnectionPool[AsyncConnection[DictRow]],
    tenant_id: UUID,
    lead_id: UUID,
) -> bool:
    # Re-verify authoritative lead state inside a tenant transaction immediately
    # before side effects so a concurrent opt-out or escalation aborts sending.
    async with with_tenant_tx(pool, tenant_id) as conn:
        cursor = await conn.execute(
            "SELECT state, suppressed_at FROM leads WHERE id = %s AND tenant_id = %s;",
            (str(lead_id), str(tenant_id)),
        )
        row = await cursor.fetchone()
    if row is None:
        return True
    state_val = LeadState(str(row["state"]))
    return state_val in TERMINAL_OR_SUPPRESSED_STATES or row["suppressed_at"] is not None


async def _mark_job_status(
    pool: AsyncConnectionPool[AsyncConnection[DictRow]],
    job: ClaimedOutboxJob,
    status: str,
    run_after: datetime | None = None,
    error_detail: str | None = None,
) -> None:
    async with with_tenant_tx(pool, job.tenant_id) as conn:
        await conn.execute(
            """
            UPDATE job_outbox
            SET status = %s,
                run_after = COALESCE(%s, run_after),
                locked_by = NULL,
                lease_expires_at = NULL,
                last_error = %s
            WHERE id = %s AND tenant_id = %s;
            """,
            (status, run_after, error_detail, str(job.id), str(job.tenant_id)),
        )


async def _move_to_dlq(
    pool: AsyncConnectionPool[AsyncConnection[DictRow]],
    job: ClaimedOutboxJob,
    error_detail: str,
) -> None:
    payload_str = json.dumps(job.payload)
    async with with_tenant_tx(pool, job.tenant_id) as conn:
        await conn.execute(
            """
            INSERT INTO dlq_jobs (outbox_job_id, tenant_id, job_type, payload_json, error_detail)
            VALUES (%s, %s, %s, %s::jsonb, %s);
            """,
            (str(job.id), str(job.tenant_id), job.job_type.value, payload_str, error_detail),
        )
        await conn.execute(
            """
            UPDATE job_outbox
            SET status = 'DEAD_LETTER',
                locked_by = NULL,
                lease_expires_at = NULL,
                last_error = %s
            WHERE id = %s AND tenant_id = %s;
            """,
            (error_detail, str(job.id), str(job.tenant_id)),
        )


async def execute_claimed_job(
    pool: AsyncConnectionPool[AsyncConnection[DictRow]],
    settings: Settings,
    job: ClaimedOutboxJob,
    dispatch_handler: DispatchHandler,
) -> None:
    if job.job_type == OutboxJobType.SEND_FOLLOWUP:
        raw_lead_id = job.payload.get("lead_id")
        if not isinstance(raw_lead_id, str):
            await _move_to_dlq(pool, job, "Missing or invalid lead_id in SEND_FOLLOWUP payload")
            return
        lead_uuid = UUID(raw_lead_id)
        if await _is_lead_suppressed_or_closed(pool, job.tenant_id, lead_uuid):
            await _mark_job_status(pool, job, status="CANCELLED_SUPPRESSED")
            return

    try:
        await dispatch_handler(job)
    except Exception as exc:
        err_msg = f"{type(exc).__name__}: {exc}"[:1000]
        if job.attempts >= job.max_attempts:
            await _move_to_dlq(pool, job, err_msg)
            return

        exponent = max(0, job.attempts - 1)
        base_delay = min(settings.outbox_max_backoff_seconds, 2**exponent)
        jitter = random.uniform(0.1, 1.0)
        next_run = datetime.now(timezone.utc) + timedelta(seconds=base_delay + jitter)
        await _mark_job_status(
            pool,
            job,
            status="PENDING",
            run_after=next_run,
            error_detail=err_msg,
        )
        return

    await _mark_job_status(pool, job, status="COMPLETED")


async def run_worker_tick(
    pool: AsyncConnectionPool[AsyncConnection[DictRow]],
    settings: Settings,
    worker_id: str,
    dispatch_handler: DispatchHandler,
    batch_size: int = 16,
) -> int:
    jobs = await claim_outbox_batch(
        pool=pool,
        worker_id=worker_id,
        lease_seconds=settings.outbox_lease_seconds,
        batch_size=batch_size,
    )
    for job in jobs:
        await execute_claimed_job(
            pool=pool,
            settings=settings,
            job=job,
            dispatch_handler=dispatch_handler,
        )
    return len(jobs)


async def run_worker_loop(
    pool: AsyncConnectionPool[AsyncConnection[DictRow]],
    settings: Settings,
    worker_id: str,
    dispatch_handler: DispatchHandler,
    idle_sleep_seconds: float = 1.5,
) -> None:
    while True:
        processed = await run_worker_tick(
            pool=pool,
            settings=settings,
            worker_id=worker_id,
            dispatch_handler=dispatch_handler,
        )
        if processed == 0:
            await asyncio.sleep(idle_sleep_seconds)