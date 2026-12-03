import json
from enum import StrEnum
from uuid import UUID

from psycopg import Error as PsycopgError
from psycopg.rows import DictRow
from psycopg_pool import AsyncConnectionPool
from pydantic import BaseModel, ConfigDict, Field

from app.core.db import DatabaseOperationError, with_tenant_tx
from psycopg import AsyncConnection


class LeadState(StrEnum):
    NEW = "NEW"
    QUALIFYING = "QUALIFYING"
    QUALIFIED = "QUALIFIED"
    FOLLOWUP_SCHEDULED = "FOLLOWUP_SCHEDULED"
    ESCALATED = "ESCALATED"
    SUPPRESSED = "SUPPRESSED"
    CLOSED = "CLOSED"


TERMINAL_OR_SUPPRESSED_STATES: frozenset[LeadState] = frozenset(
    {
        LeadState.SUPPRESSED,
        LeadState.CLOSED,
        LeadState.ESCALATED,
    }
)

ALLOWED_TRANSITIONS: dict[LeadState, frozenset[LeadState]] = {
    LeadState.NEW: frozenset(
        {
            LeadState.QUALIFYING,
            LeadState.QUALIFIED,
            LeadState.ESCALATED,
            LeadState.SUPPRESSED,
            LeadState.CLOSED,
        }
    ),
    LeadState.QUALIFYING: frozenset(
        {
            LeadState.QUALIFIED,
            LeadState.FOLLOWUP_SCHEDULED,
            LeadState.ESCALATED,
            LeadState.SUPPRESSED,
            LeadState.CLOSED,
        }
    ),
    LeadState.QUALIFIED: frozenset(
        {
            LeadState.FOLLOWUP_SCHEDULED,
            LeadState.ESCALATED,
            LeadState.SUPPRESSED,
            LeadState.CLOSED,
        }
    ),
    LeadState.FOLLOWUP_SCHEDULED: frozenset(
        {
            LeadState.QUALIFYING,
            LeadState.ESCALATED,
            LeadState.SUPPRESSED,
            LeadState.CLOSED,
        }
    ),
    LeadState.ESCALATED: frozenset({LeadState.SUPPRESSED, LeadState.CLOSED}),
    LeadState.SUPPRESSED: frozenset({LeadState.CLOSED}),
    LeadState.CLOSED: frozenset(),
}


class LeadTransitionConflictError(Exception):
    def __init__(self, lead_id: UUID, current_state: LeadState, target_state: LeadState) -> None:
        self.lead_id = lead_id
        self.current_state = current_state
        self.target_state = target_state
        super().__init__(
            f"Invalid or conflicting transition for lead={lead_id}: {current_state} -> {target_state}"
        )


class LeadRecord(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    id: UUID
    tenant_id: UUID
    state: LeadState
    version: int = Field(ge=1)
    suppressed_at_present: bool


def validate_transition(current_state: LeadState, target_state: LeadState) -> None:
    allowed = ALLOWED_TRANSITIONS.get(current_state, frozenset())
    if target_state not in allowed:
        raise LeadTransitionConflictError(
            lead_id=UUID(int=0),
            current_state=current_state,
            target_state=target_state,
        )


async def transition_lead_state(
    pool: AsyncConnectionPool[AsyncConnection[DictRow]],
    tenant_id: UUID,
    lead_id: UUID,
    expected_version: int,
    target_state: LeadState,
    enqueue_followup_key: str | None = None,
    followup_payload: dict[str, object] | None = None,
) -> LeadRecord:
    if expected_version < 1:
        raise ValueError("expected_version must be >= 1")

    try:
        async with with_tenant_tx(pool, tenant_id) as conn:
            sel_cursor = await conn.execute(
                "SELECT id, tenant_id, state, version, (suppressed_at IS NOT NULL) AS has_suppressed "
                "FROM leads WHERE id = %s AND tenant_id = %s FOR UPDATE;",
                (str(lead_id), str(tenant_id)),
            )
            current_row = await sel_cursor.fetchone()
            if current_row is None:
                raise LeadTransitionConflictError(lead_id, LeadState.NEW, target_state)

            current_state = LeadState(str(current_row["state"]))
            current_version = int(current_row["version"])
            if current_version != expected_version:
                raise LeadTransitionConflictError(lead_id, current_state, target_state)

            if target_state not in ALLOWED_TRANSITIONS.get(current_state, frozenset()):
                raise LeadTransitionConflictError(lead_id, current_state, target_state)

            sets_suppression = target_state in TERMINAL_OR_SUPPRESSED_STATES
            upd_cursor = await conn.execute(
                """
                UPDATE leads
                SET state = %s,
                    version = version + 1,
                    suppressed_at = CASE
                        WHEN %s THEN COALESCE(suppressed_at, NOW())
                        ELSE suppressed_at
                    END,
                    updated_at = NOW()
                WHERE id = %s AND tenant_id = %s AND version = %s
                RETURNING id, tenant_id, state, version, (suppressed_at IS NOT NULL) AS has_suppressed;
                """,
                (
                    target_state.value,
                    sets_suppression,
                    str(lead_id),
                    str(tenant_id),
                    expected_version,
                ),
            )
            updated = await upd_cursor.fetchone()
            if updated is None:
                raise LeadTransitionConflictError(lead_id, current_state, target_state)

            if enqueue_followup_key is not None and not sets_suppression:
                payload_json = json.dumps(followup_payload or {"lead_id": str(lead_id)})
                await conn.execute(
                    """
                    INSERT INTO job_outbox (tenant_id, job_type, idempotency_key, payload_json)
                    VALUES (%s, 'SEND_FOLLOWUP', %s, %s::jsonb)
                    ON CONFLICT (tenant_id, idempotency_key) DO NOTHING;
                    """,
                    (str(tenant_id), enqueue_followup_key, payload_json),
                )

            return LeadRecord(
                id=UUID(str(updated["id"])),
                tenant_id=UUID(str(updated["tenant_id"])),
                state=LeadState(str(updated["state"])),
                version=int(updated["version"]),
                suppressed_at_present=bool(updated["has_suppressed"]),
            )
    except PsycopgError as exc:
        raise DatabaseOperationError("Lead state transition failed") from exc