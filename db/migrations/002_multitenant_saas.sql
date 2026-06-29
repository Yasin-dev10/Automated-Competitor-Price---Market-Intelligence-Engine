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

ALTER TABLE raw_scraped_data
    ADD COLUMN IF NOT EXISTS tenant_id UUID REFERENCES tenants(id) ON DELETE CASCADE DEFAULT '00000000-0000-0000-0000-000000000001';

ALTER TABLE raw_scraped_data
    ALTER COLUMN tenant_id SET NOT NULL;

ALTER TABLE dim_product_versions
    ADD COLUMN IF NOT EXISTS tenant_id UUID REFERENCES tenants(id) ON DELETE CASCADE DEFAULT '00000000-0000-0000-0000-000000000001';

ALTER TABLE dim_product_versions
    ALTER COLUMN tenant_id SET NOT NULL;

ALTER TABLE fact_historical_prices
    ADD COLUMN IF NOT EXISTS tenant_id UUID REFERENCES tenants(id) ON DELETE CASCADE DEFAULT '00000000-0000-0000-0000-000000000001';

ALTER TABLE fact_historical_prices
    ALTER COLUMN tenant_id SET NOT NULL;

DROP VIEW IF EXISTS latest_price_matrix;
DROP VIEW IF EXISTS analytics_price_deltas;
DROP INDEX IF EXISTS idx_dim_product_versions_current;
DROP INDEX IF EXISTS idx_dim_product_versions_history;
DROP INDEX IF EXISTS idx_fact_prices_daily_unique;
DROP INDEX IF EXISTS idx_fact_prices_product_time;
DROP INDEX IF EXISTS idx_fact_prices_competitor_time;
DROP INDEX IF EXISTS idx_fact_prices_product_competitor_time;

CREATE UNIQUE INDEX IF NOT EXISTS idx_dim_product_versions_current
    ON dim_product_versions (tenant_id, competitor, product_id)
    WHERE is_current;

CREATE INDEX IF NOT EXISTS idx_dim_product_versions_history
    ON dim_product_versions (tenant_id, competitor, product_id, valid_from DESC);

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

CREATE INDEX IF NOT EXISTS idx_raw_scraped_data_tenant_scraped
    ON raw_scraped_data (tenant_id, scraped_at DESC);

CREATE INDEX IF NOT EXISTS idx_competitor_targets_tenant_enabled
    ON competitor_targets (tenant_id, enabled);

CREATE INDEX IF NOT EXISTS idx_alert_rules_tenant_enabled
    ON alert_rules (tenant_id, enabled);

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
