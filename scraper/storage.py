from __future__ import annotations

from collections.abc import Iterable
from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from scraper.currency import money_to_usd, unit_price
from scraper.models import ProductSnapshot, RawScrapeRecord
from scraper.settings import get_settings


def get_connection() -> psycopg.Connection[dict[str, Any]]:
    return psycopg.connect(get_settings().database_url, row_factory=dict_row)


def insert_raw_record(
    conn: psycopg.Connection[dict[str, Any]],
    record: RawScrapeRecord,
) -> str:
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO raw_scraped_data
                (tenant_id, competitor, source_url, http_status, scraped_at, payload)
            VALUES (%s, %s, %s, %s, %s, %s)
            RETURNING id
            """,
            (
                record.tenant_id,
                record.competitor,
                record.source_url,
                record.http_status,
                record.scraped_at,
                Jsonb(record.payload),
            ),
        )
        row = cur.fetchone()
        if row is None:
            raise RuntimeError("PostgreSQL did not return a raw scrape id.")
        return str(row["id"])


def insert_price_snapshots(
    conn: psycopg.Connection[dict[str, Any]],
    snapshots: Iterable[ProductSnapshot],
    raw_scrape_id: str | None = None,
) -> int:
    snapshot_list = list(snapshots)
    if not snapshot_list:
        return 0

    with conn.cursor() as cur:
        inserted_or_updated = 0
        for item in snapshot_list:
            product_version_id = upsert_product_dimension(cur, item)
            current_price_usd = money_to_usd(item.current_price, item.currency)
            original_price_usd = money_to_usd(item.original_price, item.currency)
            normalized_unit_price_usd = unit_price(
                current_price_usd,
                item.unit_quantity,
            )

            cur.execute(
                """
                INSERT INTO fact_historical_prices
                    (
                        raw_scrape_id,
                        tenant_id,
                        competitor,
                        product_id,
                        product_version_id,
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
                        scrape_date,
                        scraped_at
                    )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (tenant_id, competitor, product_id, scrape_date)
                DO UPDATE SET
                    raw_scrape_id = EXCLUDED.raw_scrape_id,
                    product_version_id = EXCLUDED.product_version_id,
                    product_name = EXCLUDED.product_name,
                    current_price = EXCLUDED.current_price,
                    original_price = EXCLUDED.original_price,
                    currency = EXCLUDED.currency,
                    current_price_usd = EXCLUDED.current_price_usd,
                    original_price_usd = EXCLUDED.original_price_usd,
                    unit_quantity = EXCLUDED.unit_quantity,
                    unit_label = EXCLUDED.unit_label,
                    normalized_unit_price_usd = EXCLUDED.normalized_unit_price_usd,
                    availability = EXCLUDED.availability,
                    stock_count = EXCLUDED.stock_count,
                    product_url = EXCLUDED.product_url,
                    scraped_at = EXCLUDED.scraped_at
                """,
                (
                    raw_scrape_id,
                    item.tenant_id,
                    item.competitor,
                    item.product_id,
                    product_version_id,
                    item.product_name,
                    item.current_price,
                    item.original_price,
                    item.currency,
                    current_price_usd,
                    original_price_usd,
                    item.unit_quantity,
                    item.unit_label,
                    normalized_unit_price_usd,
                    item.availability,
                    item.stock_count,
                    str(item.product_url) if item.product_url else None,
                    item.scraped_at.date(),
                    item.scraped_at,
                ),
            )
            inserted_or_updated += cur.rowcount
    return inserted_or_updated


def upsert_product_dimension(
    cur: psycopg.Cursor[dict[str, Any]],
    item: ProductSnapshot,
) -> int:
    product_url = str(item.product_url) if item.product_url else None
    cur.execute(
        """
        SELECT id, product_name, product_url
        FROM dim_product_versions
        WHERE tenant_id = %s
          AND competitor = %s
          AND product_id = %s
          AND is_current
        """,
        (item.tenant_id, item.competitor, item.product_id),
    )
    current = cur.fetchone()

    if current is None:
        cur.execute(
            """
            INSERT INTO dim_product_versions
                (tenant_id, competitor, product_id, product_name, product_url, valid_from, is_current)
            VALUES (%s, %s, %s, %s, %s, %s, true)
            RETURNING id
            """,
            (
                item.tenant_id,
                item.competitor,
                item.product_id,
                item.product_name,
                product_url,
                item.scraped_at,
            ),
        )
        row = cur.fetchone()
        if row is None:
            raise RuntimeError("PostgreSQL did not return a product version id.")
        return int(row["id"])

    if current["product_name"] == item.product_name and current["product_url"] == product_url:
        return int(current["id"])

    cur.execute(
        """
        UPDATE dim_product_versions
        SET valid_to = %s,
            is_current = false
        WHERE id = %s
        """,
        (item.scraped_at, current["id"]),
    )
    cur.execute(
        """
        INSERT INTO dim_product_versions
            (tenant_id, competitor, product_id, product_name, product_url, valid_from, is_current)
        VALUES (%s, %s, %s, %s, %s, %s, true)
        RETURNING id
        """,
        (
            item.tenant_id,
            item.competitor,
            item.product_id,
            item.product_name,
            product_url,
            item.scraped_at,
        ),
    )
    row = cur.fetchone()
    if row is None:
        raise RuntimeError("PostgreSQL did not return a product version id.")
    return int(row["id"])
