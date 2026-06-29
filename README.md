# Automated Competitor Price & Market Intelligence Engine

A multi-tenant SaaS competitor price and market intelligence engine with a Next.js tenant dashboard, FastAPI tenant router, Playwright scraper, and PostgreSQL time-series storage. Tenant data is isolated at the shared-table database layer with `tenant_id`.

## What is included

- Next.js 14 dashboard with KPI scorecards, competitor matrix, 30-day price trends, alert rules, and competitor URL management.
- FastAPI API layer with tenant-aware dependencies, dashboard analytics endpoints, settings endpoints, and on-demand scraper dispatch.
- Playwright scraper with async browser execution, user-agent rotation, polite randomized delays, retry handling for `429` and `503`, and Pydantic validation.
- Bronze and silver storage in PostgreSQL: raw JSONB payloads plus append-only historical price facts, all scoped by `tenant_id`.
- Idempotent daily fact loading keyed by competitor, SKU, and scrape date.
- Currency and unit normalization fields for USD and per-unit comparisons.
- SCD Type 2 product dimension tracking title or URL changes over time.
- Analytics helpers for price deltas, alert thresholds, and stockout risk signals.
- Market position indexing against product-level average prices.
- Promotion and markdown detection using current vs. original prices.
- Predictive stockout modeling from displayed inventory velocity.
- Deals & Threat feed that prioritizes price cuts, stockout opportunities, and pricing room.
- Streamlit dashboard kept as a local analytics surface alongside the SaaS frontend.
- Docker Compose for PostgreSQL, FastAPI, Next.js, scraper jobs, and the Streamlit dashboard.
- GitHub Actions workflow for nightly scraping.

## Project layout

```text
app/                  FastAPI app, tenant auth dependency, Streamlit dashboard, SQL loaders
config/               Target selector examples and local sample HTML
db/init.sql           Multi-tenant PostgreSQL schema, indexes, and analytical views
frontend/             Next.js 14 tenant dashboard
scraper/              Playwright engine, Pydantic models, storage, analytics
tests/                Unit tests for parsing and analytics
Dockerfile            Playwright-ready Python runtime
docker-compose.yml    PostgreSQL, API, scraper, frontend, and dashboard services
```

## Local setup

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m playwright install chromium
```

Install the Next.js dashboard dependencies:

```powershell
cd frontend
npm install
npm run build
```

Run the parser against the included sample HTML without a database:

```powershell
.\.venv\Scripts\python.exe -m scraper.engine --targets config/targets.example.json --html-file config/sample_products.html --dry-run
```

Start PostgreSQL and the dashboard:

```powershell
docker compose up postgres api dashboard
docker compose --profile frontend up frontend
```

FastAPI runs at `http://localhost:8000`; Next.js runs at `http://localhost:3000`; Streamlit remains available at `http://localhost:8501`.

Run a scraper job through Docker Compose:

```powershell
docker compose --profile jobs run --rm scraper
```

## Configuring targets

Copy `config/targets.example.json` and update each target with the competitor URL and CSS selectors used by that site. The default selectors expect stable attributes such as `data-product-card`, `data-product-name`, and `data-current-price`.

Targets support prioritized selector arrays. The scraper tries each selector in order, so a field can fall back from a primary CSS selector to alternatives such as `span[price]`, `meta[itemprop='price']`, or Playwright `xpath=...` selectors during browser waits.

Each target also supports lazy-loaded grids:

```json
{
  "max_scroll_rounds": 6,
  "scroll_pause_min_seconds": 1.5,
  "scroll_pause_max_seconds": 4.2
}
```

If a product card is discovered but validation fails, for example a price reads as `Contact Us`, the row is added to `broken_records` in the raw JSONB payload and is not inserted into `fact_historical_prices`.

The scraper stores every raw scrape payload in `raw_scraped_data` and appends validated rows to `fact_historical_prices`, so historical prices are preserved instead of overwritten.

## Storage pipeline

The PostgreSQL layer is split into:

- `tenants`, `tenant_memberships`, `tenant_api_keys`: tenant account, role, and key management.
- `competitor_targets`: tenant-owned scraper URL and selector configuration.
- `alert_rules`: tenant-owned webhook alert rules.
- `raw_scraped_data`: bronze JSONB landing table for replayable raw payloads.
- `dim_product_versions`: SCD Type 2 dimension for product title or URL changes.
- `fact_historical_prices`: daily deduplicated price facts with USD and unit-normalized fields.

If the same tenant/competitor/SKU is scraped twice on the same date, the fact row is updated rather than duplicated.

Apply migrations to an existing local database with:

```powershell
.\.venv\Scripts\python.exe -m scripts.migrate
```

## FastAPI endpoints

Local development defaults to the demo tenant. Send `X-Tenant-ID` and `X-Tenant-Role: admin` headers, or configure `JWT_SECRET` so bearer tokens can provide `tenant_id`.

- `GET /api/v1/dashboard/summary`
- `GET /api/v1/analytics/price-history?days=30`
- `GET /api/v1/competitors/urls`
- `POST /api/v1/competitors/urls`
- `GET /api/v1/alerts/rules`
- `POST /api/v1/alerts/rules`
- `POST /api/v1/scraper/dispatch`

## Dashboard

The dashboard expects `DATABASE_URL` to point at the PostgreSQL database. It reads from:

- `latest_price_matrix`
- `fact_historical_prices`
- `analytics_price_deltas`

Price alerts are shown when a product drops more than 10% within the last 48 hours.

The executive UI includes:

- Market position index: shows how far each product is above or below market average.
- Competitor matrix: highlights lowest prices in green and highest prices in red.
- 30/60/90-day price timelines by SKU and competitor.
- Deals & Threat feed: priority alerts for undercutting, stockout risk, and pricing opportunities.

Seed a richer local demo dataset with:

```powershell
.\.venv\Scripts\python.exe -m scripts.seed_demo_intelligence
```

Run webhook alert checks with:

```powershell
$env:ALERT_WEBHOOK_URL = "https://example.com/webhook"
.\.venv\Scripts\python.exe -m scripts.run_alerts --threshold-pct -15
```

Run tenant alert rules from the database:

```powershell
.\.venv\Scripts\python.exe -m scripts.run_alerts --use-db-rules
```

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest
```
