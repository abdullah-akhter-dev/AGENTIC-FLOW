CREATE TABLE IF NOT EXISTS tenant_usage_quotas (
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    period_start DATE NOT NULL,
    reserved_tokens BIGINT NOT NULL DEFAULT 0,
    consumed_tokens BIGINT NOT NULL DEFAULT 0,
    hard_limit_tokens BIGINT NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (tenant_id, period_start),
    CONSTRAINT chk_quota_reserved_nonneg CHECK (reserved_tokens >= 0),
    CONSTRAINT chk_quota_consumed_nonneg CHECK (consumed_tokens >= 0),
    CONSTRAINT chk_quota_hard_limit_positive CHECK (hard_limit_tokens > 0)
);

ALTER TABLE tenant_usage_quotas ENABLE ROW LEVEL SECURITY;
ALTER TABLE tenant_usage_quotas FORCE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS tenant_usage_quotas_fail_closed_isolation ON tenant_usage_quotas;
CREATE POLICY tenant_usage_quotas_fail_closed_isolation ON tenant_usage_quotas
    AS PERMISSIVE
    FOR ALL
    TO agenticflow_app
    USING (
        NULLIF(current_setting('app.current_tenant_id', true), '') IS NOT NULL
        AND NULLIF(current_setting('app.current_tenant_id', true), '') ~* '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
        AND tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
    )
    WITH CHECK (
        NULLIF(current_setting('app.current_tenant_id', true), '') IS NOT NULL
        AND NULLIF(current_setting('app.current_tenant_id', true), '') ~* '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
        AND tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
    );

CREATE TABLE IF NOT EXISTS processed_stripe_events (
    event_id TEXT PRIMARY KEY,
    stripe_object_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    event_created_at BIGINT NOT NULL,
    processed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_stripe_event_id_nonempty CHECK (length(btrim(event_id)) > 0),
    CONSTRAINT chk_stripe_event_ts_positive CHECK (event_created_at > 0)
);

CREATE TABLE IF NOT EXISTS subscriptions (
    stripe_subscription_id TEXT PRIMARY KEY,
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    status TEXT NOT NULL,
    plan_tier TEXT NOT NULL,
    last_event_created_at BIGINT NOT NULL DEFAULT 0,
    last_event_id TEXT NOT NULL DEFAULT '',
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_subscriptions_status CHECK (
        status IN ('active', 'trialing', 'past_due', 'canceled', 'unpaid', 'incomplete', 'incomplete_expired')
    ),
    CONSTRAINT chk_subscriptions_plan_tier CHECK (plan_tier IN ('free', 'starter', 'growth', 'scale')),
    CONSTRAINT chk_subscriptions_event_ts_nonneg CHECK (last_event_created_at >= 0)
);

CREATE INDEX IF NOT EXISTS idx_subscriptions_tenant ON subscriptions (tenant_id);

ALTER TABLE subscriptions ENABLE ROW LEVEL SECURITY;
ALTER TABLE subscriptions FORCE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS subscriptions_fail_closed_isolation ON subscriptions;
CREATE POLICY subscriptions_fail_closed_isolation ON subscriptions
    AS PERMISSIVE
    FOR ALL
    TO agenticflow_app
    USING (
        NULLIF(current_setting('app.current_tenant_id', true), '') IS NOT NULL
        AND NULLIF(current_setting('app.current_tenant_id', true), '') ~* '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
        AND tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
    )
    WITH CHECK (
        NULLIF(current_setting('app.current_tenant_id', true), '') IS NOT NULL
        AND NULLIF(current_setting('app.current_tenant_id', true), '') ~* '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
        AND tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
    );

CREATE TABLE IF NOT EXISTS job_outbox (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    job_type TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    payload_json JSONB NOT NULL,
    status TEXT NOT NULL DEFAULT 'PENDING',
    attempts INT NOT NULL DEFAULT 0,
    max_attempts INT NOT NULL DEFAULT 6,
    run_after TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    locked_by TEXT,
    locked_at TIMESTAMPTZ,
    lease_expires_at TIMESTAMPTZ,
    last_error TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_outbox_job_type CHECK (job_type IN ('SEND_FOLLOWUP', 'SCORE_LEAD', 'DRAFT_KB')),
    CONSTRAINT chk_outbox_status CHECK (
        status IN ('PENDING', 'PROCESSING', 'COMPLETED', 'DEAD_LETTER', 'CANCELLED_SUPPRESSED')
    ),
    CONSTRAINT chk_outbox_attempts_nonneg CHECK (attempts >= 0),
    CONSTRAINT chk_outbox_max_attempts_positive CHECK (max_attempts >= 1),
    CONSTRAINT uq_outbox_tenant_idempotency UNIQUE (tenant_id, idempotency_key)
);

CREATE INDEX IF NOT EXISTS idx_outbox_poll
    ON job_outbox (status, run_after ASC)
    WHERE status = 'PENDING';

CREATE INDEX IF NOT EXISTS idx_outbox_lease_expiry
    ON job_outbox (status, lease_expires_at ASC)
    WHERE status = 'PROCESSING';

ALTER TABLE job_outbox ENABLE ROW LEVEL SECURITY;
ALTER TABLE job_outbox FORCE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS job_outbox_fail_closed_isolation ON job_outbox;
CREATE POLICY job_outbox_fail_closed_isolation ON job_outbox
    AS PERMISSIVE
    FOR ALL
    TO agenticflow_app
    USING (
        NULLIF(current_setting('app.current_tenant_id', true), '') IS NOT NULL
        AND NULLIF(current_setting('app.current_tenant_id', true), '') ~* '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
        AND tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
    )
    WITH CHECK (
        NULLIF(current_setting('app.current_tenant_id', true), '') IS NOT NULL
        AND NULLIF(current_setting('app.current_tenant_id', true), '') ~* '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
        AND tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
    );

CREATE TABLE IF NOT EXISTS dlq_jobs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    outbox_job_id UUID NOT NULL,
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    job_type TEXT NOT NULL,
    payload_json JSONB NOT NULL,
    error_detail TEXT NOT NULL,
    moved_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_dlq_job_type CHECK (job_type IN ('SEND_FOLLOWUP', 'SCORE_LEAD', 'DRAFT_KB'))
);

CREATE INDEX IF NOT EXISTS idx_dlq_jobs_tenant_moved ON dlq_jobs (tenant_id, moved_at DESC);

ALTER TABLE dlq_jobs ENABLE ROW LEVEL SECURITY;
ALTER TABLE dlq_jobs FORCE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS dlq_jobs_fail_closed_isolation ON dlq_jobs;
CREATE POLICY dlq_jobs_fail_closed_isolation ON dlq_jobs
    AS PERMISSIVE
    FOR ALL
    TO agenticflow_app
    USING (
        NULLIF(current_setting('app.current_tenant_id', true), '') IS NOT NULL
        AND NULLIF(current_setting('app.current_tenant_id', true), '') ~* '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
        AND tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
    )
    WITH CHECK (
        NULLIF(current_setting('app.current_tenant_id', true), '') IS NOT NULL
        AND NULLIF(current_setting('app.current_tenant_id', true), '') ~* '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
        AND tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
    );

GRANT SELECT, INSERT, UPDATE, DELETE ON
    tenant_usage_quotas,
    subscriptions,
    job_outbox,
    dlq_jobs
TO agenticflow_app;
GRANT SELECT, INSERT ON processed_stripe_events TO agenticflow_app;