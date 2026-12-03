-- Knowledge base schema (PostgreSQL + pgvector)
--
-- Design summary
-- --------------
-- knowledge_categories : one row per "type of knowledge" (e.g. 股價, 法規,
--   公司基本資料). Each category carries its own ttl_seconds and
--   similarity_threshold, so freshness policy is data, not code.
-- knowledge_entries     : one row per scraped/ingested fact. Deduplicated
--   two ways: an exact (category_id, source_key) unique key, and a
--   pgvector cosine-similarity search over `embedding` for near-duplicate
--   content that arrives under a different URL/wording.
-- knowledge_entry_versions : append-only history, written whenever a
--   refresh changes content_hash, so nothing is silently overwritten.
-- fetch_log             : audit trail of every KB lookup, so you can see
--   hit/miss/stale-serve rates per category and tune ttl_seconds later.

CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pgcrypto; -- gen_random_uuid()

CREATE TABLE IF NOT EXISTS knowledge_categories (
    id                    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    slug                  TEXT UNIQUE NOT NULL,          -- e.g. "stock-prices"
    name                  TEXT NOT NULL,                 -- e.g. "股價資訊"
    description           TEXT,
    ttl_seconds           INTEGER NOT NULL DEFAULT 604800,   -- 7 days
    similarity_threshold  REAL NOT NULL DEFAULT 0.86,        -- cosine sim to count as "same fact"
    embedding_dim         INTEGER NOT NULL DEFAULT 1536,     -- must match embeddings.py model
    created_at            TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at            TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS knowledge_entries (
    id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    category_id       UUID NOT NULL REFERENCES knowledge_categories(id) ON DELETE CASCADE,
    source_url        TEXT,
    source_key        TEXT NOT NULL,   -- canonicalized URL, or slugified query text if no URL
    title             TEXT,
    content           TEXT NOT NULL,
    content_hash      TEXT NOT NULL,   -- sha256 of normalized content; unchanged hash on refresh = skip re-embed
    embedding         vector(1536),    -- dimension fixed system-wide; see embeddings.py
    metadata          JSONB NOT NULL DEFAULT '{}',
    status            TEXT NOT NULL DEFAULT 'fresh'
                        CHECK (status IN ('fresh', 'stale', 'refreshing', 'error')),
    fetched_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at        TIMESTAMPTZ NOT NULL,
    last_checked_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    fetch_error       TEXT,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (category_id, source_key)
);

CREATE INDEX IF NOT EXISTS idx_knowledge_entries_expires_at ON knowledge_entries (expires_at);
CREATE INDEX IF NOT EXISTS idx_knowledge_entries_category   ON knowledge_entries (category_id);
-- HNSW index for cosine similarity search (pgvector >= 0.5.0)
CREATE INDEX IF NOT EXISTS idx_knowledge_entries_embedding
    ON knowledge_entries USING hnsw (embedding vector_cosine_ops);

CREATE TABLE IF NOT EXISTS knowledge_entry_versions (
    id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    entry_id      UUID NOT NULL REFERENCES knowledge_entries(id) ON DELETE CASCADE,
    content       TEXT NOT NULL,
    content_hash  TEXT NOT NULL,
    source_url    TEXT,
    fetched_at    TIMESTAMPTZ NOT NULL,
    archived_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_knowledge_entry_versions_entry ON knowledge_entry_versions (entry_id);

CREATE TABLE IF NOT EXISTS fetch_log (
    id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    category_id   UUID REFERENCES knowledge_categories(id) ON DELETE SET NULL,
    entry_id      UUID REFERENCES knowledge_entries(id) ON DELETE SET NULL,
    trigger       TEXT NOT NULL CHECK (trigger IN ('miss', 'stale_lazy', 'manual_refresh')),
    query_text    TEXT,
    source_url    TEXT,
    outcome       TEXT NOT NULL CHECK (
                    outcome IN ('kb_hit_fresh', 'kb_hit_stale_served', 'scraped_new',
                                'scraped_refresh', 'scrape_failed')
                  ),
    -- Set when the scraper is an external agent that has its own run/thread
    -- id (e.g. Foundry Agent Service's run.id — see foundry_agent_scraper.py).
    -- Lets a caller that only knows that run id (e.g. the usage dashboard,
    -- correlating via its own telemetry) look up whether a given run was a
    -- KB hit or a fresh scrape, via GET /api/knowledge/activity?run_id=...
    agent_run_id  TEXT,
    latency_ms    INTEGER,
    error_message TEXT,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_fetch_log_created_at  ON fetch_log (created_at);
CREATE INDEX IF NOT EXISTS idx_fetch_log_category    ON fetch_log (category_id);
CREATE INDEX IF NOT EXISTS idx_fetch_log_agent_run_id ON fetch_log (agent_run_id);

-- Seed a couple of example categories with different TTLs.
INSERT INTO knowledge_categories (slug, name, description, ttl_seconds, similarity_threshold)
VALUES
    ('stock-prices',   '股價資訊',     '即時/近即時股價與市場數據',       3600,      0.90),
    ('regulations',    '法規與政策',   '法規條文、主管機關公告',           2592000,   0.85),
    ('company-profile','公司基本資料', '公司登記、董監事、資本額等靜態資料', 7776000,   0.85)
ON CONFLICT (slug) DO NOTHING;
