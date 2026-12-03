import hashlib
import hmac
import json
import time
from datetime import date
from enum import StrEnum
from urllib.parse import urlencode
from uuid import UUID

import httpx
from psycopg import Error as PsycopgError
from psycopg.rows import DictRow
from psycopg_pool import AsyncConnectionPool
from pydantic import BaseModel, ConfigDict, Field

from app.core.config import Settings
from app.core.db import DatabaseOperationError, with_system_tx, with_tenant_tx
from psycopg import AsyncConnection


class PlanTier(StrEnum):
    FREE = "free"
    STARTER = "starter"
    GROWTH = "growth"
    SCALE = "scale"


class SubscriptionStatus(StrEnum):
    ACTIVE = "active"
    TRIALING = "trialing"
    PAST_DUE = "past_due"
    CANCELED = "canceled"
    UNPAID = "unpaid"
    INCOMPLETE = "incomplete"
    INCOMPLETE_EXPIRED = "incomplete_expired"


PLAN_TOKEN_LIMITS: dict[PlanTier, int] = {
    PlanTier.FREE: 100_000,
    PlanTier.STARTER: 1_500_000,
    PlanTier.GROWTH: 6_000_000,
    PlanTier.SCALE: 25_000_000,
}


class StripeSignatureError(Exception):
    pass


class StripeUpstreamError(RuntimeError):
    pass


class CheckoutSessionRequest(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    tenant_id: UUID
    plan_tier: PlanTier
    price_id: str = Field(min_length=4, max_length=120)
    success_url: str = Field(min_length=8, max_length=500)
    cancel_url: str = Field(min_length=8, max_length=500)


class CheckoutSessionResponse(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    session_id: str
    checkout_url: str


class WebhookProcessingResult(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    event_id: str
    duplicate_event: bool
    state_applied: bool
    subscription_id: str | None = None
    plan_tier: PlanTier | None = None


def verify_stripe_signature(
    raw_body: bytes,
    signature_header: str,
    webhook_secret: str,
    tolerance_seconds: int = 300,
    now_epoch: int | None = None,
) -> None:
    if not webhook_secret.strip():
        raise StripeSignatureError("Stripe webhook secret is not configured")
    if not signature_header.strip():
        raise StripeSignatureError("Missing Stripe-Signature header")

    timestamp_val: int | None = None
    v1_signatures: list[str] = []

    for part in signature_header.split(","):
        key, _, val = part.strip().partition("=")
        if key == "t":
            try:
                timestamp_val = int(val)
            except ValueError as exc:
                raise StripeSignatureError("Invalid timestamp in Stripe-Signature") from exc
        elif key == "v1" and val:
            v1_signatures.append(val)

    if timestamp_val is None or not v1_signatures:
        raise StripeSignatureError("Malformed Stripe-Signature header")

    current_ts = int(time.time()) if now_epoch is None else now_epoch
    if abs(current_ts - timestamp_val) > tolerance_seconds:
        raise StripeSignatureError("Stripe webhook timestamp outside replay tolerance window")

    signed_payload = f"{timestamp_val}.".encode("utf-8") + raw_body
    expected_digest = hmac.new(
        webhook_secret.encode("utf-8"),
        signed_payload,
        hashlib.sha256,
    ).hexdigest()

    if not any(hmac.compare_digest(expected_digest, candidate) for candidate in v1_signatures):
        raise StripeSignatureError("Invalid Stripe HMAC signature")


async def create_stripe_checkout_session(
    settings: Settings,
    request: CheckoutSessionRequest,
) -> CheckoutSessionResponse:
    if request.plan_tier == PlanTier.FREE:
        raise ValueError("Cannot create Stripe checkout session for free tier")

    secret_key = settings.stripe_secret_key.get_secret_value().strip()
    if not secret_key:
        raise StripeUpstreamError("Stripe secret key is not configured")

    form_data = urlencode(
        {
            "mode": "subscription",
            "line_items[0][price]": request.price_id,
            "line_items[0][quantity]": "1",
            "success_url": request.success_url,
            "cancel_url": request.cancel_url,
            "client_reference_id": str(request.tenant_id),
            "metadata[tenant_id]": str(request.tenant_id),
            "metadata[plan_tier]": request.plan_tier.value,
            "subscription_data[metadata][tenant_id]": str(request.tenant_id),
            "subscription_data[metadata][plan_tier]": request.plan_tier.value,
        }
    )

    timeout = httpx.Timeout(
        connect=settings.llm_connect_timeout_seconds,
        read=settings.llm_read_timeout_seconds,
        write=settings.llm_connect_timeout_seconds,
        pool=settings.llm_connect_timeout_seconds,
    )
    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.post(
            "https://api.stripe.com/v1/checkout/sessions",
            headers={
                "Authorization": f"Bearer {secret_key}",
                "Content-Type": "application/x-www-form-urlencoded",
            },
            content=form_data.encode("utf-8"),
        )

    if response.status_code >= 400:
        raise StripeUpstreamError(f"Stripe checkout API returned HTTP {response.status_code}")

    payload = response.json()
    session_id = str(payload.get("id", "")).strip()
    checkout_url = str(payload.get("url", "")).strip()
    if not session_id or not checkout_url:
        raise StripeUpstreamError("Stripe checkout response missing session id or url")

    return CheckoutSessionResponse(session_id=session_id, checkout_url=checkout_url)


def _map_stripe_subscription_status(raw_status: str) -> SubscriptionStatus:
    try:
        return SubscriptionStatus(raw_status.strip().lower())
    except ValueError:
        return SubscriptionStatus.INCOMPLETE


def _extract_plan_tier(metadata: dict[str, object]) -> PlanTier:
    raw_tier = str(metadata.get("plan_tier", PlanTier.STARTER.value)).strip().lower()
    try:
        return PlanTier(raw_tier)
    except ValueError:
        return PlanTier.STARTER


async def process_verified_stripe_event(
    pool: AsyncConnectionPool[AsyncConnection[DictRow]],
    raw_body: bytes,
    period_start: date,
) -> WebhookProcessingResult:
    try:
        event_obj = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise ValueError("Invalid JSON payload in Stripe webhook") from exc

    if not isinstance(event_obj, dict):
        raise ValueError("Stripe webhook event root must be an object")

    event_id = str(event_obj.get("id", "")).strip()
    event_type = str(event_obj.get("type", "")).strip()
    event_created_at = int(event_obj.get("created", 0))
    data_block = event_obj.get("data")
    if not event_id or not event_type or event_created_at <= 0 or not isinstance(data_block, dict):
        raise ValueError("Missing required Stripe event fields")

    obj_data = data_block.get("object")
    if not isinstance(obj_data, dict):
        raise ValueError("Stripe event data.object must be an object")

    raw_metadata = obj_data.get("metadata")
    metadata: dict[str, object] = dict(raw_metadata) if isinstance(raw_metadata, dict) else {}

    raw_tenant_id = metadata.get("tenant_id") or obj_data.get("client_reference_id")
    if not isinstance(raw_tenant_id, str) or not raw_tenant_id.strip():
        return WebhookProcessingResult(
            event_id=event_id,
            duplicate_event=False,
            state_applied=False,
        )

    tenant_uuid = UUID(raw_tenant_id.strip())
    stripe_object_id = str(obj_data.get("id", event_id)).strip()
    subscription_id = str(obj_data.get("subscription") or obj_data.get("id") or "").strip()
    plan_tier = _extract_plan_tier(metadata)

    if event_type == "customer.subscription.deleted":
        sub_status = SubscriptionStatus.CANCELED
        effective_tier = PlanTier.FREE
    elif event_type == "invoice.payment_failed":
        sub_status = SubscriptionStatus.PAST_DUE
        effective_tier = plan_tier
    else:
        raw_sub_status = str(obj_data.get("status", SubscriptionStatus.ACTIVE.value))
        sub_status = _map_stripe_subscription_status(raw_sub_status)
        effective_tier = plan_tier

    try:
        async with with_system_tx(pool) as sys_conn:
            # Record event_id atomically first so concurrent replays never execute twice.
            ins_cur = await sys_conn.execute(
                """
                INSERT INTO processed_stripe_events (
                    event_id, stripe_object_id, event_type, event_created_at
                )
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (event_id) DO NOTHING
                RETURNING event_id;
                """,
                (event_id, stripe_object_id, event_type, event_created_at),
            )
            inserted_row = await ins_cur.fetchone()
    except PsycopgError as exc:
        raise DatabaseOperationError("Failed to record Stripe event in ledger") from exc

    if inserted_row is None:
        return WebhookProcessingResult(
            event_id=event_id,
            duplicate_event=True,
            state_applied=False,
            subscription_id=subscription_id or None,
            plan_tier=effective_tier,
        )

    if not subscription_id:
        return WebhookProcessingResult(
            event_id=event_id,
            duplicate_event=False,
            state_applied=False,
        )

    new_limit = PLAN_TOKEN_LIMITS[effective_tier]
    try:
        async with with_tenant_tx(pool, tenant_uuid) as tx_conn:
            await tx_conn.execute(
                """
                INSERT INTO subscriptions (
                    stripe_subscription_id,
                    tenant_id,
                    status,
                    plan_tier,
                    last_event_created_at,
                    last_event_id
                )
                VALUES (%s, %s, %s, %s, %s, %s)
                ON CONFLICT (stripe_subscription_id) DO NOTHING;
                """,
                (
                    subscription_id,
                    str(tenant_uuid),
                    sub_status.value,
                    effective_tier.value,
                    event_created_at,
                    event_id,
                ),
            )

            # Enforce strict monotonic ordering so an older out-of-order event
            # cannot overwrite a newer subscription transition.
            upd_cur = await tx_conn.execute(
                """
                UPDATE subscriptions
                SET status = %s,
                    plan_tier = %s,
                    last_event_created_at = %s,
                    last_event_id = %s,
                    updated_at = NOW()
                WHERE stripe_subscription_id = %s
                  AND tenant_id = %s
                  AND (
                      last_event_created_at < %s
                      OR (last_event_created_at = %s AND last_event_id < %s)
                  )
                RETURNING stripe_subscription_id;
                """,
                (
                    sub_status.value,
                    effective_tier.value,
                    event_created_at,
                    event_id,
                    subscription_id,
                    str(tenant_uuid),
                    event_created_at,
                    event_created_at,
                    event_id,
                ),
            )
            updated_row = await upd_cur.fetchone()
            if updated_row is None:
                return WebhookProcessingResult(
                    event_id=event_id,
                    duplicate_event=False,
                    state_applied=False,
                    subscription_id=subscription_id,
                    plan_tier=effective_tier,
                )

            await tx_conn.execute(
                """
                UPDATE tenants
                SET plan_tier = %s
                WHERE id = %s;
                """,
                (effective_tier.value, str(tenant_uuid)),
            )

            await tx_conn.execute(
                """
                INSERT INTO tenant_usage_quotas (
                    tenant_id,
                    period_start,
                    reserved_tokens,
                    consumed_tokens,
                    hard_limit_tokens
                )
                VALUES (%s, %s, 0, 0, %s)
                ON CONFLICT (tenant_id, period_start)
                DO UPDATE SET
                    hard_limit_tokens = EXCLUDED.hard_limit_tokens,
                    updated_at = NOW();
                """,
                (str(tenant_uuid), period_start, new_limit),
            )
    except PsycopgError as exc:
        raise DatabaseOperationError("Failed to apply monotonic Stripe subscription state") from exc

    return WebhookProcessingResult(
        event_id=event_id,
        duplicate_event=False,
        state_applied=True,
        subscription_id=subscription_id,
        plan_tier=effective_tier,
    )