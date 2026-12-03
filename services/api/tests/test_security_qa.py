import asyncio
import hashlib
import hmac
import json
import os
import time
from collections.abc import AsyncIterator
from datetime import date
from pathlib import Path
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from psycopg.rows import DictRow
from psycopg_pool import AsyncConnectionPool

from app.core.config import Settings
from app.core.db import create_db_pool, with_system_tx, with_tenant_tx
from app.core.quota import QuotaExceededError, token_quota_lease
from app.modules.billing.service import process_verified_stripe_event, verify_stripe_signature
from app.modules.leads.state_machine import LeadState, transition_lead_state
from app.workers.outbox_worker import ClaimedOutboxJob, execute_claimed_job


def _test_settings() -> Settings:
    dsn = os.environ.get("TEST_DATABASE_URL", "").strip()
    if not dsn:
        pytest.skip("TEST_DATABASE_URL is not set; skipping integration concurrency QA suite")
    return Settings(
        app_env="test",  # type: ignore[arg-type]
        database_url=dsn,  # type: ignore[arg-type]
        stripe_webhook_secret="whsec_test_signing_key_123456",  # type: ignore[arg-type]
        db_pool_min_size=2,
        db_pool_max_size=12,
    )


async def _apply_migrations_if_present(pool: AsyncConnectionPool[DictRow]) -> None:
    migrations_dir = Path(__file__).resolve().parents[3] / "supabase" / "migrations"
    sql_files = sorted(migrations_dir.glob("*.sql"))
    async with with_system_tx(pool) as conn:
        for sql_file in sql_files:
            sql_text = sql_file.read_text(encoding="utf-8")
            await conn.execute(sql_text)


@pytest_asyncio.fixture
async def db_pool() -> AsyncIterator[AsyncConnectionPool[DictRow]]:
    settings = _test_settings()
    pool = create_db_pool(settings)
    await pool.open()
    await _apply_migrations_if_present(pool)
    try:
        yield pool
    finally:
        await pool.close()


async def _seed_tenant(pool: AsyncConnectionPool[DictRow], slug_prefix: str) -> UUID:
    tenant_id = uuid4()
    slug = f"{slug_prefix}-{tenant_id.hex[:8]}"
    async with with_system_tx(pool) as conn:
        await conn.execute(
            "INSERT INTO tenants (id, slug, plan_tier) VALUES (%s, %s, 'free');",
            (str(tenant_id), slug),
        )
    return tenant_id


@pytest.mark.asyncio
async def test_cross_tenant_rls_isolation_and_fail_closed(db_pool: AsyncConnectionPool[DictRow]) -> None:
    tenant_a = await _seed_tenant(db_pool, "alpha")
    tenant_b = await _seed_tenant(db_pool, "beta")
    lead_a_id = uuid4()
    lead_b_id = uuid4()

    async with with_tenant_tx(db_pool, tenant_a) as conn_a:
        await conn_a.execute(
            "INSERT INTO leads (id, tenant_id, state, version) VALUES (%s, %s, 'NEW', 1);",
            (str(lead_a_id), str(tenant_a)),
        )
    async with with_tenant_tx(db_pool, tenant_b) as conn_b:
        await conn_b.execute(
            "INSERT INTO leads (id, tenant_id, state, version) VALUES (%s, %s, 'NEW', 1);",
            (str(lead_b_id), str(tenant_b)),
        )

    async with with_tenant_tx(db_pool, tenant_a) as conn_a_read:
        cur = await conn_a_read.execute("SELECT id FROM leads;")
        visible_ids = {UUID(str(r["id"])) for r in await cur.fetchall()}
    assert visible_ids == {lead_a_id}

    async with with_system_tx(db_pool) as sys_conn:
        cur_unset = await sys_conn.execute("SELECT id FROM leads;")
        assert await cur_unset.fetchall() == []


@pytest.mark.asyncio
async def test_toctou_quota_burst_race(db_pool: AsyncConnectionPool[DictRow]) -> None:
    tenant_id = await _seed_tenant(db_pool, "quota")
    period_start = date.today().replace(day=1)
    hard_limit = 3_000
    per_request = 1_000

    async with with_tenant_tx(db_pool, tenant_id) as conn:
        await conn.execute(
            """
            INSERT INTO tenant_usage_quotas (
                tenant_id, period_start, reserved_tokens, consumed_tokens, hard_limit_tokens
            )
            VALUES (%s, %s, 0, 0, %s);
            """,
            (str(tenant_id), period_start, hard_limit),
        )

    async def _attempt_reservation() -> bool:
        try:
            async with token_quota_lease(
                pool=db_pool,
                tenant_id=tenant_id,
                period_start=period_start,
                estimated_tokens=per_request,
                max_estimated_tokens=8_192,
            ) as holder:
                await asyncio.sleep(0.02)
                holder[0] = per_request
            return True
        except QuotaExceededError:
            return False

    results = await asyncio.gather(*[_attempt_reservation() for _ in range(10)])
    assert sum(1 for ok in results if ok) == 3
    assert sum(1 for ok in results if not ok) == 7

    async with with_tenant_tx(db_pool, tenant_id) as conn:
        cur = await conn.execute(
            """
            SELECT reserved_tokens, consumed_tokens
            FROM tenant_usage_quotas
            WHERE tenant_id = %s AND period_start = %s;
            """,
            (str(tenant_id), period_start),
        )
        row = await cur.fetchone()
    assert row is not None
    assert int(row["reserved_tokens"]) == 0
    assert int(row["consumed_tokens"]) <= hard_limit


@pytest.mark.asyncio
async def test_out_of_order_stripe_webhook_and_replay(db_pool: AsyncConnectionPool[DictRow]) -> None:
    tenant_id = await _seed_tenant(db_pool, "billing")
    period_start = date.today().replace(day=1)
    secret = "whsec_test_signing_key_123456"
    sub_id = f"sub_{uuid4().hex[:12]}"
    now_ts = int(time.time())

    newer_event_payload = json.dumps(
        {
            "id": f"evt_newer_{uuid4().hex[:8]}",
            "type": "customer.subscription.updated",
            "created": now_ts,
            "data": {
                "object": {
                    "id": sub_id,
                    "status": "active",
                    "metadata": {"tenant_id": str(tenant_id), "plan_tier": "growth"},
                }
            },
        }
    ).encode("utf-8")

    older_event_payload = json.dumps(
        {
            "id": f"evt_older_{uuid4().hex[:8]}",
            "type": "customer.subscription.deleted",
            "created": now_ts - 120,
            "data": {
                "object": {
                    "id": sub_id,
                    "status": "canceled",
                    "metadata": {"tenant_id": str(tenant_id), "plan_tier": "free"},
                }
            },
        }
    ).encode("utf-8")

    def _sign(raw: bytes, ts: int) -> str:
        digest = hmac.new(secret.encode("utf-8"), f"{ts}.".encode("utf-8") + raw, hashlib.sha256).hexdigest()
        return f"t={ts},v1={digest}"

    verify_stripe_signature(newer_event_payload, _sign(newer_event_payload, now_ts), secret, now_epoch=now_ts)
    res_newer = await process_verified_stripe_event(db_pool, newer_event_payload, period_start)
    assert res_newer.state_applied is True

    res_replay = await process_verified_stripe_event(db_pool, newer_event_payload, period_start)
    assert res_replay.duplicate_event is True

    verify_stripe_signature(older_event_payload, _sign(older_event_payload, now_ts), secret, now_epoch=now_ts)
    res_older = await process_verified_stripe_event(db_pool, older_event_payload, period_start)
    assert res_older.state_applied is False

    async with with_tenant_tx(db_pool, tenant_id) as conn:
        cur = await conn.execute(
            "SELECT plan_tier, status FROM subscriptions WHERE stripe_subscription_id = %s;",
            (sub_id,),
        )
        sub_row = await cur.fetchone()
    assert sub_row is not None
    assert str(sub_row["plan_tier"]) == "growth"
    assert str(sub_row["status"]) == "active"


@pytest.mark.asyncio
async def test_lead_suppression_aborts_scheduled_followup(db_pool: AsyncConnectionPool[DictRow]) -> None:
    settings = _test_settings()
    tenant_id = await _seed_tenant(db_pool, "supp")
    lead_id = uuid4()
    outbox_id = uuid4()

    async with with_tenant_tx(db_pool, tenant_id) as conn:
        await conn.execute(
            "INSERT INTO leads (id, tenant_id, state, version) VALUES (%s, %s, 'FOLLOWUP_SCHEDULED', 1);",
            (str(lead_id), str(tenant_id)),
        )
        await conn.execute(
            """
            INSERT INTO job_outbox (
                id, tenant_id, job_type, idempotency_key, payload_json, status, attempts
            )
            VALUES (%s, %s, 'SEND_FOLLOWUP', %s, %s::jsonb, 'PROCESSING', 1);
            """,
            (
                str(outbox_id),
                str(tenant_id),
                f"followup-{lead_id}",
                json.dumps({"lead_id": str(lead_id)}),
            ),
        )

    await transition_lead_state(
        pool=db_pool,
        tenant_id=tenant_id,
        lead_id=lead_id,
        expected_version=1,
        target_state=LeadState.SUPPRESSED,
    )

    dispatched_jobs: list[str] = []

    async def _fake_dispatch(job: ClaimedOutboxJob) -> None:
        dispatched_jobs.append(str(job.id))

    claimed_job = ClaimedOutboxJob(
        id=outbox_id,
        tenant_id=tenant_id,
        job_type="SEND_FOLLOWUP",  # type: ignore[arg-type]
        idempotency_key=f"followup-{lead_id}",
        payload={"lead_id": str(lead_id)},
        attempts=1,
        max_attempts=6,
    )
    await execute_claimed_job(
        pool=db_pool,
        settings=settings,
        job=claimed_job,
        dispatch_handler=_fake_dispatch,
    )

    assert dispatched_jobs == []
    async with with_tenant_tx(db_pool, tenant_id) as conn:
        cur = await conn.execute(
            "SELECT status FROM job_outbox WHERE id = %s;",
            (str(outbox_id),),
        )
        row = await cur.fetchone()
    assert row is not None
    assert str(row["status"]) == "CANCELLED_SUPPRESSED"