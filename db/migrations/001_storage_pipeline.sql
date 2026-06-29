CREATE TABLE IF NOT EXISTS dim_product_versions (
    id BIGSERIAL PRIMARY KEY,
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
    ON dim_product_versions (competitor, product_id)
    WHERE is_current;

CREATE INDEX IF NOT EXISTS idx_dim_product_versions_history
    ON dim_product_versions (competitor, product_id, valid_from DESC);

ALTER TABLE fact_historical_prices
    ADD COLUMN IF NOT EXISTS product_version_id BIGINT REFERENCES dim_product_versions(id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS current_price_usd NUMERIC(12, 2),
    ADD COLUMN IF NOT EXISTS original_price_usd NUMERIC(12, 2),
    ADD COLUMN IF NOT EXISTS unit_quantity NUMERIC(12, 4) NOT NULL DEFAULT 1 CHECK (unit_quantity > 0),
    ADD COLUMN IF NOT EXISTS unit_label TEXT NOT NULL DEFAULT 'each',
    ADD COLUMN IF NOT EXISTS normalized_unit_price_usd NUMERIC(12, 2),
    ADD COLUMN IF NOT EXISTS scrape_date DATE;

UPDATE fact_historical_prices
SET scrape_date = scraped_at::date
WHERE scrape_date IS NULL;

ALTER TABLE fact_historical_prices
    ALTER COLUMN scrape_date SET NOT NULL;

WITH ranked AS (
    SELECT
        id,
        ROW_NUMBER() OVER (
            PARTITION BY competitor, product_id, scrape_date
            ORDER BY scraped_at DESC, id DESC
        ) AS rn
    FROM fact_historical_prices
)
DELETE FROM fact_historical_prices f
USING ranked r
WHERE f.id = r.id
  AND r.rn > 1;

CREATE UNIQUE INDEX IF NOT EXISTS idx_fact_prices_daily_unique
    ON fact_historical_prices (competitor, product_id, scrape_date);

DROP VIEW IF EXISTS latest_price_matrix;
DROP VIEW IF EXISTS analytics_price_deltas;

INSERT INTO dim_product_versions
    (competitor, product_id, product_name, product_url, valid_from, is_current)
SELECT DISTINCT ON (competitor, product_id)
    competitor,
    product_id,
    product_name,
    product_url,
    scraped_at,
    true
FROM fact_historical_prices
ORDER BY competitor, product_id, scraped_at DESC
ON CONFLICT DO NOTHING;

UPDATE fact_historical_prices f
SET product_version_id = d.id
FROM dim_product_versions d
WHERE f.product_version_id IS NULL
  AND f.competitor = d.competitor
  AND f.product_id = d.product_id
  AND d.is_current;

CREATE OR REPLACE VIEW analytics_price_deltas AS
WITH ordered AS (
    SELECT
        *,
        LAG(current_price) OVER (
            PARTITION BY competitor, product_id
            ORDER BY scraped_at
        ) AS previous_price,
        LAG(scraped_at) OVER (
            PARTITION BY competitor, product_id
            ORDER BY scraped_at
        ) AS previous_scraped_at
    FROM fact_historical_prices
)
SELECT
    id,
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
            PARTITION BY competitor, product_id
            ORDER BY scraped_at DESC
        ) AS rn
    FROM fact_historical_prices
)
SELECT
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
