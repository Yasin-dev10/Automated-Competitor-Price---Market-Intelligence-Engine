from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import UUID

import pandas as pd
import psycopg

from scraper.models import DEFAULT_TENANT_ID
from scraper.settings import get_settings


def read_sql(query: str, params: tuple | None = None) -> pd.DataFrame:
    with psycopg.connect(get_settings().database_url) as conn:
        with conn.cursor() as cur:
            cur.execute(query, params)
            columns = [column.name for column in cur.description]
            return pd.DataFrame(cur.fetchall(), columns=columns)


def _sample_history() -> pd.DataFrame:
    now = datetime.now(timezone.utc)
    rows = []
    products = [
        ("SKU-1001", "Acme Noise Canceling Headphones"),
        ("SKU-1002", "Acme Smart Speaker Mini"),
        ("SKU-1003", "Acme 4K Action Camera"),
    ]
    competitors = {
        "Demo Shop": [219.99, 199.99, 179.99],
        "Market Hub": [229.99, 205.49, 174.99],
        "Value Cart": [214.99, 188.99, 169.99],
    }
    for product_index, (product_id, product_name) in enumerate(products):
        for competitor, prices in competitors.items():
            for day_index, price in enumerate(prices):
                rows.append(
                    {
                        "competitor": competitor,
                        "tenant_id": DEFAULT_TENANT_ID,
                        "product_id": product_id,
                        "product_name": product_name,
                        "current_price": price - product_index * 18,
                        "current_price_usd": price - product_index * 18,
                        "currency": "USD",
                        "unit_quantity": 1.0,
                        "unit_label": "each",
                        "normalized_unit_price_usd": price - product_index * 18,
                        "availability": "In Stock",
                        "stock_count": max(3, 42 - day_index * 9 - product_index * 5),
                        "scraped_at": now - timedelta(days=2 - day_index),
                    }
                )
    return pd.DataFrame(rows)


def _sample_matrix() -> pd.DataFrame:
    history = _sample_history()
    latest = history.sort_values("scraped_at").groupby(
        ["competitor", "product_id"], as_index=False
    ).tail(1)
    latest = latest.copy()
    latest["original_price"] = latest["current_price"] * 1.18
    latest["original_price_usd"] = latest["original_price"]
    latest["product_url"] = None
    return latest.sort_values(["product_id", "current_price"]).reset_index(drop=True)


def _sample_alerts() -> pd.DataFrame:
    now = datetime.now(timezone.utc)
    return pd.DataFrame(
        [
            {
                "competitor": "Value Cart",
                "tenant_id": DEFAULT_TENANT_ID,
                "product_id": "SKU-1001",
                "product_name": "Acme Noise Canceling Headphones",
                "previous_price": 188.99,
                "current_price": 169.99,
                "price_delta": -19.00,
                "price_delta_pct": -10.05,
                "currency": "USD",
                "scraped_at": now,
            }
        ]
    )


def load_latest_matrix(tenant_id: UUID = DEFAULT_TENANT_ID) -> pd.DataFrame:
    try:
        return read_sql(
            """
            SELECT
                tenant_id,
                competitor,
                product_id,
                product_name,
                current_price::float AS current_price,
                original_price::float AS original_price,
                currency,
                current_price_usd::float AS current_price_usd,
                original_price_usd::float AS original_price_usd,
                unit_quantity::float AS unit_quantity,
                unit_label,
                normalized_unit_price_usd::float AS normalized_unit_price_usd,
                availability,
                stock_count,
                product_url,
                scraped_at
            FROM latest_price_matrix
            WHERE tenant_id = %s
            ORDER BY product_id, current_price ASC
            """,
            (tenant_id,),
        )
    except psycopg.Error:
        return _sample_matrix()


def load_price_history(days: int = 30, tenant_id: UUID = DEFAULT_TENANT_ID) -> pd.DataFrame:
    try:
        return read_sql(
            """
            SELECT
                tenant_id,
                competitor,
                product_id,
                product_name,
                current_price::float AS current_price,
                current_price_usd::float AS current_price_usd,
                currency,
                unit_quantity::float AS unit_quantity,
                unit_label,
                normalized_unit_price_usd::float AS normalized_unit_price_usd,
                availability,
                stock_count,
                scraped_at
            FROM fact_historical_prices
            WHERE tenant_id = %s
              AND scraped_at >= now() - (%s::int * interval '1 day')
            ORDER BY scraped_at ASC
            """,
            (tenant_id, days),
        )
    except psycopg.Error:
        return _sample_history()


def load_recent_drop_alerts(
    threshold_pct: float = -10.0,
    tenant_id: UUID = DEFAULT_TENANT_ID,
) -> pd.DataFrame:
    try:
        return read_sql(
            """
            SELECT
                tenant_id,
                competitor,
                product_id,
                product_name,
                previous_price::float AS previous_price,
                current_price::float AS current_price,
                price_delta::float AS price_delta,
                price_delta_pct::float AS price_delta_pct,
                currency,
                scraped_at
            FROM analytics_price_deltas
            WHERE tenant_id = %s
              AND scraped_at >= now() - interval '48 hours'
              AND price_delta_pct <= %s
            ORDER BY price_delta_pct ASC
            """,
            (tenant_id, threshold_pct),
        )
    except psycopg.Error:
        alerts = _sample_alerts()
        return alerts[alerts["price_delta_pct"] <= threshold_pct]
