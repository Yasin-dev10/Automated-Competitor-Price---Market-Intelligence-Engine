CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE IF NOT EXISTS tenants (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name TEXT NOT NULL,
    slug TEXT NOT NULL UNIQUE,
    plan TEXT NOT NULL DEFAULT 'starter',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

INSERT INTO tenants (id, name, slug, plan)
VALUES ('00000000-0000-0000-0000-000000000001', 'Demo Tenant', 'demo', 'starter')
ON CONFLICT (id) DO NOTHING;

CREATE TABLE IF NOT EXISTS tenant_memberships (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    user_email TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('admin', 'viewer')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, user_email)
);

CREATE TABLE IF NOT EXISTS tenant_api_keys (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    key_prefix TEXT NOT NULL,
    key_hash TEXT NOT NULL,
    label TEXT NOT NULL,
    last_used_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    revoked_at TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_tenant_api_keys_active
    ON tenant_api_keys (tenant_id, key_prefix)
    WHERE revoked_at IS NULL;

CREATE TABLE IF NOT EXISTS competitor_targets (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    competitor TEXT NOT NULL,
    url TEXT NOT NULL,
    selectors JSONB NOT NULL DEFAULT '{}'::jsonb,
    enabled BOOLEAN NOT NULL DEFAULT true,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, competitor, url)
);

CREATE INDEX IF NOT EXISTS idx_competitor_targets_tenant_enabled
    ON competitor_targets (tenant_id, enabled);

CREATE TABLE IF NOT EXISTS alert_rules (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    competitor TEXT,
    product_id TEXT,
    threshold_pct NUMERIC(6, 2) NOT NULL DEFAULT -10,
    channel TEXT NOT NULL DEFAULT 'webhook',
    destination TEXT NOT NULL,
    enabled BOOLEAN NOT NULL DEFAULT true,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_alert_rules_tenant_enabled
    ON alert_rules (tenant_id, enabled);

CREATE TABLE IF NOT EXISTS raw_scraped_data (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE DEFAULT '00000000-0000-0000-0000-000000000001',
    competitor TEXT NOT NULL,
    source_url TEXT NOT NULL,
    http_status INTEGER,
    scraped_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    payload JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_raw_scraped_data_tenant_scraped
    ON raw_scraped_data (tenant_id, scraped_at DESC);

CREATE INDEX IF NOT EXISTS idx_raw_scraped_data_payload_gin
    ON raw_scraped_data USING GIN (payload);

CREATE TABLE IF NOT EXISTS dim_product_versions (
    id BIGSERIAL PRIMARY KEY,
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE DEFAULT '00000000-0000-0000-0000-000000000001',
    competitor TEXT NOT NULL,
    product_id TEXT NOT NULL,
    product_name TEXT NOT NULL,
    product_url TEXT,
    category TEXT,
    valid_from TIMESTAMPTZ NOT NULL,
    valid_to TIMESTAMPTZ,
    is_current BOOLEAN NOT NULL DEFAULT true,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_dim_product_versions_current
    ON dim_product_versions (tenant_id, competitor, product_id)
    WHERE is_current;

CREATE INDEX IF NOT EXISTS idx_dim_product_versions_history
    ON dim_product_versions (tenant_id, competitor, product_id, valid_from DESC);

CREATE TABLE IF NOT EXISTS fact_historical_prices (
    id BIGSERIAL PRIMARY KEY,
    raw_scrape_id UUID REFERENCES raw_scraped_data(id) ON DELETE SET NULL,
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE DEFAULT '00000000-0000-0000-0000-000000000001',
    competitor TEXT NOT NULL,
    product_id TEXT NOT NULL,
    product_version_id BIGINT REFERENCES dim_product_versions(id) ON DELETE SET NULL,
    product_name TEXT NOT NULL,
    current_price NUMERIC(12, 2) NOT NULL CHECK (current_price >= 0),
    original_price NUMERIC(12, 2) CHECK (original_price >= 0),
    currency CHAR(3) NOT NULL DEFAULT 'USD',
    current_price_usd NUMERIC(12, 2),
    original_price_usd NUMERIC(12, 2),
    unit_quantity NUMERIC(12, 4) NOT NULL DEFAULT 1 CHECK (unit_quantity > 0),
    unit_label TEXT NOT NULL DEFAULT 'each',
    normalized_unit_price_usd NUMERIC(12, 2),
    availability TEXT NOT NULL,
    stock_count INTEGER CHECK (stock_count >= 0),
    product_url TEXT,
    scrape_date DATE NOT NULL,
    scraped_at TIMESTAMPTZ NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_fact_prices_daily_unique
    ON fact_historical_prices (tenant_id, competitor, product_id, scrape_date);

CREATE INDEX IF NOT EXISTS idx_tenant_scraped
    ON fact_historical_prices (tenant_id, scraped_at DESC);

CREATE INDEX IF NOT EXISTS idx_fact_prices_product_time
    ON fact_historical_prices (tenant_id, product_id, scraped_at DESC);

CREATE INDEX IF NOT EXISTS idx_fact_prices_competitor_time
    ON fact_historical_prices (tenant_id, competitor, scraped_at DESC);

CREATE INDEX IF NOT EXISTS idx_fact_prices_product_competitor_time
    ON fact_historical_prices (tenant_id, product_id, competitor, scraped_at DESC);

DROP VIEW IF EXISTS latest_price_matrix;
DROP VIEW IF EXISTS analytics_price_deltas;

CREATE OR REPLACE VIEW analytics_price_deltas AS
WITH ordered AS (
    SELECT
        *,
        LAG(current_price) OVER (
            PARTITION BY tenant_id, competitor, product_id
            ORDER BY scraped_at
        ) AS previous_price,
        LAG(scraped_at) OVER (
            PARTITION BY tenant_id, competitor, product_id
            ORDER BY scraped_at
        ) AS previous_scraped_at
    FROM fact_historical_prices
)
SELECT
    id,
    tenant_id,
    competitor,
    product_id,
    product_name,
    current_price,
    current_price_usd,
    previous_price,
    current_price - previous_price AS price_delta,
    CASE
        WHEN previous_price IS NULL OR previous_price = 0 THEN NULL
        ELSE ROUND(((current_price - previous_price) / previous_price) * 100, 2)
    END AS price_delta_pct,
    currency,
    unit_quantity,
    unit_label,
    normalized_unit_price_usd,
    availability,
    stock_count,
    scraped_at,
    previous_scraped_at
FROM ordered;

CREATE OR REPLACE VIEW latest_price_matrix AS
WITH ranked AS (
    SELECT
        *,
        ROW_NUMBER() OVER (
            PARTITION BY tenant_id, competitor, product_id
            ORDER BY scraped_at DESC
        ) AS rn
    FROM fact_historical_prices
)
SELECT
    tenant_id,
    competitor,
    product_id,
    product_name,
    current_price,
    original_price,
    currency,
    current_price_usd,
    original_price_usd,
    unit_quantity,
    unit_label,
    normalized_unit_price_usd,
    availability,
    stock_count,
    product_url,
    scraped_at
FROM ranked
WHERE rn = 1;
