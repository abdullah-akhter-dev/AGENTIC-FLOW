CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS kb_chunks (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    kb_version INT NOT NULL DEFAULT 1,
    source_ref TEXT NOT NULL,
    content TEXT NOT NULL,
    embedding vector(1536),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_kb_chunks_version_positive CHECK (kb_version >= 1),
    CONSTRAINT chk_kb_chunks_content_nonempty CHECK (length(btrim(content)) > 0)
);

CREATE INDEX IF NOT EXISTS idx_kb_chunks_tenant_version ON kb_chunks (tenant_id, kb_version);
CREATE INDEX IF NOT EXISTS idx_kb_chunks_embedding_hnsw
    ON kb_chunks USING hnsw (embedding vector_cosine_ops)
    WITH (m = 16, ef_construction = 64);

ALTER TABLE kb_chunks ENABLE ROW LEVEL SECURITY;
ALTER TABLE kb_chunks FORCE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS kb_chunks_fail_closed_isolation ON kb_chunks;
CREATE POLICY kb_chunks_fail_closed_isolation ON kb_chunks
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

CREATE TABLE IF NOT EXISTS kb_drafts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    question_cluster TEXT NOT NULL,
    proposed_answer TEXT NOT NULL,
    source_query_count INT NOT NULL DEFAULT 1,
    status TEXT NOT NULL DEFAULT 'DRAFT',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_kb_drafts_cluster_nonempty CHECK (length(btrim(question_cluster)) > 0),
    CONSTRAINT chk_kb_drafts_answer_nonempty CHECK (length(btrim(proposed_answer)) > 0),
    CONSTRAINT chk_kb_drafts_query_count_positive CHECK (source_query_count >= 1),
    CONSTRAINT chk_kb_drafts_status CHECK (status IN ('DRAFT', 'APPROVED', 'REJECTED'))
);

CREATE INDEX IF NOT EXISTS idx_kb_drafts_tenant_status ON kb_drafts (tenant_id, status, created_at DESC);

ALTER TABLE kb_drafts ENABLE ROW LEVEL SECURITY;
ALTER TABLE kb_drafts FORCE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS kb_drafts_fail_closed_isolation ON kb_drafts;
CREATE POLICY kb_drafts_fail_closed_isolation ON kb_drafts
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

CREATE TABLE IF NOT EXISTS semantic_cache_entries (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    kb_version INT NOT NULL DEFAULT 1,
    query_hash TEXT NOT NULL,
    query_text TEXT NOT NULL,
    embedding vector(1536) NOT NULL,
    response_json JSONB NOT NULL,
    hit_count INT NOT NULL DEFAULT 1,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_semantic_cache_version_positive CHECK (kb_version >= 1),
    CONSTRAINT chk_semantic_cache_hit_count CHECK (hit_count >= 1),
    CONSTRAINT uq_semantic_cache_tenant_ver_hash UNIQUE (tenant_id, kb_version, query_hash)
);

CREATE INDEX IF NOT EXISTS idx_semantic_cache_tenant_ver ON semantic_cache_entries (tenant_id, kb_version);
CREATE INDEX IF NOT EXISTS idx_semantic_cache_embedding_hnsw
    ON semantic_cache_entries USING hnsw (embedding vector_cosine_ops)
    WITH (m = 16, ef_construction = 64);

ALTER TABLE semantic_cache_entries ENABLE ROW LEVEL SECURITY;
ALTER TABLE semantic_cache_entries FORCE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS semantic_cache_fail_closed_isolation ON semantic_cache_entries;
CREATE POLICY semantic_cache_fail_closed_isolation ON semantic_cache_entries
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

GRANT SELECT, INSERT, UPDATE, DELETE ON kb_chunks, kb_drafts, semantic_cache_entries TO agenticflow_app;