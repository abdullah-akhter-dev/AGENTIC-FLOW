from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import date, datetime, timezone
from uuid import UUID

from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response, status
from fastapi.responses import PlainTextResponse
from psycopg import AsyncConnection, Error as PsycopgError
from psycopg.rows import DictRow
from psycopg_pool import AsyncConnectionPool
from pydantic import BaseModel, ConfigDict, Field

from app.core.auth import AuthenticatedTenantContext, TenantRole, require_tenant_roles
from app.core.config import Settings, get_settings
from app.core.db import DatabaseOperationError, create_db_pool
from app.core.quota import QuotaExceededError
from app.core.rate_limit import RateLimitBucketScope, enforce_rate_limit
from app.modules.billing.service import (
    CheckoutSessionRequest,
    CheckoutSessionResponse,
    StripeSignatureError,
    StripeUpstreamError,
    WebhookProcessingResult,
    create_stripe_checkout_session,
    process_verified_stripe_event,
    verify_stripe_signature,
)
from app.modules.kb_chat.service import (
    ChatReplyPayload,
    UpstreamLLMError,
    answer_kb_chat_query,
)
from app.modules.leads.state_machine import (
    LeadRecord,
    LeadState,
    LeadTransitionConflictError,
    transition_lead_state,
)
from app.modules.seo.service import (
    LocalSeoTarget,
    ProgrammaticSeoDocument,
    build_xml_sitemap,
    generate_programmatic_seo_document,
)


class ChatQueryRequest(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    tenant_id: UUID
    kb_version: int = Field(default=1, ge=1)
    query: str = Field(min_length=1, max_length=2000)
    embedding: list[float] = Field(min_length=8, max_length=3072)
    estimated_tokens: int = Field(default=800, gt=0, le=8192)
    require_complex_reasoning: bool = False


class LeadTransitionRequest(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    expected_version: int = Field(ge=1)
    target_state: LeadState
    enqueue_followup_key: str | None = Field(default=None, max_length=200)
    followup_payload: dict[str, object] | None = None


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    pool = create_db_pool(settings)
    await pool.open()
    app.state.db_pool = pool
    try:
        yield
    finally:
        await pool.close()


app = FastAPI(title="AgenticFlow API", version="1.0.0", lifespan=lifespan)


def _get_pool(request: Request) -> AsyncConnectionPool[AsyncConnection[DictRow]]:
    pool = getattr(request.app.state, "db_pool", None)
    if not isinstance(pool, AsyncConnectionPool):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database pool is not initialized",
        )
    return pool


def _client_ip(request: Request) -> str:
    forwarded_for = request.headers.get("X-Forwarded-For", "").strip()
    if forwarded_for:
        first_hop = forwarded_for.split(",")[0].strip()
        if first_hop:
            return first_hop
    return request.client.host if request.client else "unknown"


@app.get("/health")
async def health_check(request: Request) -> dict[str, str]:
    pool = _get_pool(request)
    try:
        async with pool.connection() as conn:
            await conn.execute("SELECT 1;")
        return {"status": "ok", "database": "connected"}
    except PsycopgError:
        return {"status": "degraded", "database": "unreachable"}


@app.post("/api/v1/chat/query", response_model=ChatReplyPayload)
async def chat_query_endpoint(
    payload: ChatQueryRequest,
    request: Request,
    settings: Settings = Depends(get_settings),
) -> ChatReplyPayload:
    await enforce_rate_limit(RateLimitBucketScope.PUBLIC_WIDGET_IP, _client_ip(request))
    await enforce_rate_limit(RateLimitBucketScope.PUBLIC_WIDGET_TENANT, str(payload.tenant_id))

    pool = _get_pool(request)
    period_start = date.today().replace(day=1)
    try:
        return await answer_kb_chat_query(
            pool=pool,
            settings=settings,
            tenant_id=payload.tenant_id,
            kb_version=payload.kb_version,
            raw_query=payload.query,
            query_embedding=payload.embedding,
            period_start=period_start,
            estimated_tokens=payload.estimated_tokens,
            require_complex_reasoning=payload.require_complex_reasoning,
        )
    except QuotaExceededError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Monthly token quota exceeded",
        ) from exc
    except (UpstreamLLMError, DatabaseOperationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Upstream processing failure",
        ) from exc


@app.post("/api/v1/leads/{lead_id}/transition", response_model=LeadRecord)
async def transition_lead_endpoint(
    lead_id: UUID,
    payload: LeadTransitionRequest,
    request: Request,
    auth_ctx: AuthenticatedTenantContext = Depends(
        require_tenant_roles(frozenset({TenantRole.OWNER, TenantRole.ADMIN, TenantRole.MEMBER}))
    ),
) -> LeadRecord:
    await enforce_rate_limit(RateLimitBucketScope.TENANT_API, str(auth_ctx.tenant_id))
    pool = _get_pool(request)
    try:
        return await transition_lead_state(
            pool=pool,
            tenant_id=auth_ctx.tenant_id,
            lead_id=lead_id,
            expected_version=payload.expected_version,
            target_state=payload.target_state,
            enqueue_followup_key=payload.enqueue_followup_key,
            followup_payload=payload.followup_payload,
        )
    except LeadTransitionConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except DatabaseOperationError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to transition lead state",
        ) from exc


@app.post("/api/v1/seo/document", response_model=ProgrammaticSeoDocument)
async def create_seo_document_endpoint(
    target: LocalSeoTarget,
    request: Request,
    response: Response,
    auth_ctx: AuthenticatedTenantContext = Depends(
        require_tenant_roles(frozenset({TenantRole.OWNER, TenantRole.ADMIN}))
    ),
) -> ProgrammaticSeoDocument:
    if target.tenant_id != auth_ctx.tenant_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Tenant mismatch in SEO payload",
        )
    await enforce_rate_limit(RateLimitBucketScope.TENANT_API, str(auth_ctx.tenant_id))
    doc = generate_programmatic_seo_document(target=target)
    response.headers["Cache-Control"] = doc.cache_control_header
    return doc


@app.post("/api/v1/seo/sitemap.xml", response_class=PlainTextResponse)
async def seo_sitemap_endpoint(
    targets: list[LocalSeoTarget],
    request: Request,
    auth_ctx: AuthenticatedTenantContext = Depends(
        require_tenant_roles(frozenset({TenantRole.OWNER, TenantRole.ADMIN}))
    ),
) -> PlainTextResponse:
    if any(item.tenant_id != auth_ctx.tenant_id for item in targets):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cross-tenant SEO target rejected",
        )
    await enforce_rate_limit(RateLimitBucketScope.TENANT_API, str(auth_ctx.tenant_id))
    xml_body = build_xml_sitemap(targets=targets)
    return PlainTextResponse(content=xml_body, media_type="application/xml")


@app.post("/api/v1/billing/checkout-session", response_model=CheckoutSessionResponse)
async def checkout_session_endpoint(
    payload: CheckoutSessionRequest,
    request: Request,
    settings: Settings = Depends(get_settings),
    auth_ctx: AuthenticatedTenantContext = Depends(
        require_tenant_roles(frozenset({TenantRole.OWNER, TenantRole.ADMIN}))
    ),
) -> CheckoutSessionResponse:
    if payload.tenant_id != auth_ctx.tenant_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Tenant mismatch in checkout request",
        )
    await enforce_rate_limit(RateLimitBucketScope.TENANT_API, str(auth_ctx.tenant_id))
    try:
        return await create_stripe_checkout_session(settings=settings, request=payload)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except StripeUpstreamError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc


@app.post("/api/v1/webhooks/stripe", response_model=WebhookProcessingResult)
async def stripe_webhook_endpoint(
    request: Request,
    stripe_signature: str = Header(default="", alias="Stripe-Signature"),
    settings: Settings = Depends(get_settings),
) -> WebhookProcessingResult:
    raw_body = await request.body()
    try:
        verify_stripe_signature(
            raw_body=raw_body,
            signature_header=stripe_signature,
            webhook_secret=settings.stripe_webhook_secret.get_secret_value(),
            tolerance_seconds=settings.stripe_webhook_tolerance_seconds,
        )
    except StripeSignatureError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    pool = _get_pool(request)
    period_start = datetime.now(timezone.utc).date().replace(day=1)
    try:
        return await process_verified_stripe_event(
            pool=pool,
            raw_body=raw_body,
            period_start=period_start,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except DatabaseOperationError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(exc),
        ) from exc