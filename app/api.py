from __future__ import annotations

import asyncio
from decimal import Decimal
from typing import Any
from uuid import UUID

import pandas as pd
import psycopg
from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, HttpUrl
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.db import load_latest_matrix, load_price_history, load_recent_drop_alerts
from app.tenant import TenantContext, require_admin, require_tenant
from scraper.analytics import calculate_market_position
from scraper.engine import run_targets
from scraper.models import TargetConfig
from scraper.settings import get_settings
from scraper.storage import get_connection

app = FastAPI(title="Competitor Price Intelligence API", version="1.0.0")

settings = get_settings()
app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_origin],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class CompetitorTargetCreate(BaseModel):
    competitor: str = Field(min_length=1)
    url: HttpUrl
    selectors: dict[str, Any] = Field(default_factory=dict)
    enabled: bool = True


class AlertRuleCreate(BaseModel):
    name: str = Field(min_length=1)
    competitor: str | None = None
    product_id: str | None = None
    threshold_pct: Decimal = Decimal("-10")
    channel: str = "webhook"
    destination: str = Field(min_length=1)
    enabled: bool = True


class ScraperDispatchRequest(BaseModel):
    target_ids: list[UUID] | None = None


def _records(frame: pd.DataFrame) -> list[dict[str, Any]]:
    if frame.empty:
        return []
    cleaned = frame.astype(object).where(pd.notnull(frame), None)
    return cleaned.to_dict(orient="records")


def _tenant_targets(tenant_id: UUID, target_ids: list[UUID] | None = None) -> list[TargetConfig]:
    query = """
        SELECT id, competitor, url, selectors
        FROM competitor_targets
        WHERE tenant_id = %s
          AND enabled
    """
    params: list[Any] = [tenant_id]
    if target_ids:
        query += " AND id = ANY(%s)"
        params.append(target_ids)
    query += " ORDER BY competitor, url"

    with get_connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(query, params)
            rows = cur.fetchall()

    targets: list[TargetConfig] = []
    for row in rows:
        selectors = row.get("selectors") or {}
        targets.append(
            TargetConfig.model_validate(
                {
                    "tenant_id": tenant_id,
                    "competitor": row["competitor"],
                    "url": row["url"],
                    **selectors,
                }
            )
        )
    return targets


async def _dispatch_scraper_job(tenant_id: UUID, target_ids: list[UUID] | None) -> None:
    targets = _tenant_targets(tenant_id, target_ids)
    if targets:
        await run_targets(targets, dry_run=False)


def _dispatch_scraper_job_sync(tenant_id: UUID, target_ids: list[UUID] | None) -> None:
    asyncio.run(_dispatch_scraper_job(tenant_id, target_ids))


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/v1/dashboard/summary")
def dashboard_summary(context: TenantContext = Depends(require_tenant)) -> dict[str, Any]:
    matrix = load_latest_matrix(context.tenant_id)
    history = load_price_history(30, context.tenant_id)
    alerts = load_recent_drop_alerts(-10.0, context.tenant_id)
    market = calculate_market_position(matrix)

    market_position_index = None
    if not market.empty:
        market_position_index = round(float(market["market_position_pct"].mean()), 2)

    latest_scrape = None
    if not history.empty:
        latest_scrape = str(pd.to_datetime(history["scraped_at"]).max())

    return {
        "tenant_id": str(context.tenant_id),
        "market_position_index": market_position_index,
        "total_monitored_skus": int(matrix["product_id"].nunique()) if not matrix.empty else 0,
        "active_competitors": int(matrix["competitor"].nunique()) if not matrix.empty else 0,
        "price_drop_alerts_48h": int(len(alerts)),
        "latest_scrape": latest_scrape,
        "competitor_matrix": _records(matrix),
    }


@app.get("/api/v1/analytics/price-history")
def price_history(
    days: int = 30,
    product_id: str | None = None,
    context: TenantContext = Depends(require_tenant),
) -> dict[str, Any]:
    history = load_price_history(days, context.tenant_id)
    if product_id and not history.empty:
        history = history[history["product_id"] == product_id]
    return {"tenant_id": str(context.tenant_id), "data": _records(history)}


@app.get("/api/v1/competitors/urls")
def list_competitor_urls(context: TenantContext = Depends(require_tenant)) -> list[dict[str, Any]]:
    try:
        with get_connection() as conn:
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute(
                    """
                    SELECT id, competitor, url, selectors, enabled, created_at, updated_at
                    FROM competitor_targets
                    WHERE tenant_id = %s
                    ORDER BY competitor, url
                    """,
                    (context.tenant_id,),
                )
                return [dict(row) for row in cur.fetchall()]
    except psycopg.Error:
        return []


@app.post("/api/v1/competitors/urls", status_code=status.HTTP_201_CREATED)
def create_competitor_url(
    payload: CompetitorTargetCreate,
    context: TenantContext = Depends(require_tenant),
) -> dict[str, Any]:
    require_admin(context)
    with get_connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                INSERT INTO competitor_targets
                    (tenant_id, competitor, url, selectors, enabled)
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (tenant_id, competitor, url)
                DO UPDATE SET
                    selectors = EXCLUDED.selectors,
                    enabled = EXCLUDED.enabled,
                    updated_at = now()
                RETURNING id, competitor, url, selectors, enabled, created_at, updated_at
                """,
                (
                    context.tenant_id,
                    payload.competitor,
                    str(payload.url),
                    Jsonb(payload.selectors),
                    payload.enabled,
                ),
            )
            row = cur.fetchone()
        conn.commit()
    if row is None:
        raise HTTPException(status_code=500, detail="Target was not saved.")
    return dict(row)


@app.delete("/api/v1/competitors/urls/{target_id}")
def delete_competitor_url(
    target_id: UUID,
    context: TenantContext = Depends(require_tenant),
) -> dict[str, bool]:
    require_admin(context)
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "DELETE FROM competitor_targets WHERE tenant_id = %s AND id = %s",
                (context.tenant_id, target_id),
            )
        conn.commit()
    return {"deleted": True}


@app.get("/api/v1/alerts/rules")
def list_alert_rules(context: TenantContext = Depends(require_tenant)) -> list[dict[str, Any]]:
    try:
        with get_connection() as conn:
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute(
                    """
                    SELECT id, name, competitor, product_id, threshold_pct, channel,
                           destination, enabled, created_at, updated_at
                    FROM alert_rules
                    WHERE tenant_id = %s
                    ORDER BY created_at DESC
                    """,
                    (context.tenant_id,),
                )
                return [dict(row) for row in cur.fetchall()]
    except psycopg.Error:
        return []


@app.post("/api/v1/alerts/rules", status_code=status.HTTP_201_CREATED)
def create_alert_rule(
    payload: AlertRuleCreate,
    context: TenantContext = Depends(require_tenant),
) -> dict[str, Any]:
    require_admin(context)
    with get_connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                INSERT INTO alert_rules
                    (tenant_id, name, competitor, product_id, threshold_pct,
                     channel, destination, enabled)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id, name, competitor, product_id, threshold_pct,
                          channel, destination, enabled, created_at, updated_at
                """,
                (
                    context.tenant_id,
                    payload.name,
                    payload.competitor,
                    payload.product_id,
                    payload.threshold_pct,
                    payload.channel,
                    payload.destination,
                    payload.enabled,
                ),
            )
            row = cur.fetchone()
        conn.commit()
    if row is None:
        raise HTTPException(status_code=500, detail="Alert rule was not saved.")
    return dict(row)


@app.post("/api/v1/scraper/dispatch", status_code=status.HTTP_202_ACCEPTED)
def dispatch_scraper(
    payload: ScraperDispatchRequest,
    background_tasks: BackgroundTasks,
    context: TenantContext = Depends(require_tenant),
) -> dict[str, Any]:
    require_admin(context)
    targets = _tenant_targets(context.tenant_id, payload.target_ids)
    background_tasks.add_task(_dispatch_scraper_job_sync, context.tenant_id, payload.target_ids)
    return {
        "tenant_id": str(context.tenant_id),
        "status": "accepted",
        "target_count": len(targets),
    }
