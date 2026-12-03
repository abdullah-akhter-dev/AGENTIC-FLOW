CREATE EXTENSION IF NOT EXISTS pgcrypto;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'agenticflow_app') THEN
        CREATE ROLE agenticflow_app LOGIN NOBYPASSRLS NOSUPERUSER NOCREATEDB NOCREATEROLE;
    END IF;
END
$$;

CREATE TABLE IF NOT EXISTS tenants (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    slug TEXT NOT NULL UNIQUE,
    plan_tier TEXT NOT NULL DEFAULT 'free',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_tenants_slug_nonempty CHECK (length(btrim(slug)) > 0),
    CONSTRAINT chk_tenants_plan_tier CHECK (plan_tier IN ('free', 'starter', 'growth', 'scale'))
);

CREATE TABLE IF NOT EXISTS leads (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    external_ref TEXT,
    state TEXT NOT NULL DEFAULT 'NEW',
    version INT NOT NULL DEFAULT 1,
    suppressed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_leads_state CHECK (
        state IN (
            'NEW',
            'QUALIFYING',
            'QUALIFIED',
            'FOLLOWUP_SCHEDULED',
            'ESCALATED',
            'SUPPRESSED',
            'CLOSED'
        )
    ),
    CONSTRAINT chk_leads_version_positive CHECK (version >= 1),
    CONSTRAINT chk_leads_suppression_consistency CHECK (
        (state IN ('SUPPRESSED', 'CLOSED', 'ESCALATED') AND suppressed_at IS NOT NULL)
        OR (state NOT IN ('SUPPRESSED', 'CLOSED', 'ESCALATED') AND suppressed_at IS NULL)
    )
);

CREATE INDEX IF NOT EXISTS idx_leads_tenant_state ON leads (tenant_id, state);
CREATE INDEX IF NOT EXISTS idx_leads_tenant_updated ON leads (tenant_id, updated_at DESC);

ALTER TABLE leads ENABLE ROW LEVEL SECURITY;
ALTER TABLE leads FORCE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS leads_fail_closed_isolation ON leads;
CREATE POLICY leads_fail_closed_isolation ON leads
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

GRANT USAGE ON SCHEMA public TO agenticflow_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON tenants, leads TO agenticflow_app;