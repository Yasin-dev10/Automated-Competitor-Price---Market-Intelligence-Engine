from __future__ import annotations

import argparse
import os
from uuid import UUID

import requests
from psycopg.rows import dict_row

from app.db import load_recent_drop_alerts
from scraper.models import DEFAULT_TENANT_ID
from scraper.storage import get_connection


def format_alert(row) -> str:
    return (
        f"Price cut alert: {row['competitor']} dropped {row['product_name']} "
        f"({row['product_id']}) from {row['previous_price']:.2f} to "
        f"{row['current_price']:.2f} ({row['price_delta_pct']:.1f}%)."
    )


def send_webhook(webhook_url: str, message: str) -> None:
    response = requests.post(webhook_url, json={"text": message}, timeout=10)
    response.raise_for_status()


def load_alert_rules(tenant_id: UUID | None = None) -> list[dict]:
    query = """
        SELECT tenant_id, name, competitor, product_id, threshold_pct, channel, destination
        FROM alert_rules
        WHERE enabled
    """
    params: tuple = ()
    if tenant_id:
        query += " AND tenant_id = %s"
        params = (tenant_id,)

    with get_connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(query, params)
            return [dict(row) for row in cur.fetchall()]


def dispatch_database_rules(dry_run: bool, tenant_id: UUID | None = None) -> int:
    sent = 0
    for rule in load_alert_rules(tenant_id):
        alerts = load_recent_drop_alerts(
            float(rule["threshold_pct"]),
            tenant_id=rule["tenant_id"],
        )
        if rule.get("competitor"):
            alerts = alerts[alerts["competitor"] == rule["competitor"]]
        if rule.get("product_id"):
            alerts = alerts[alerts["product_id"] == rule["product_id"]]

        for _, row in alerts.iterrows():
            message = format_alert(row)
            if dry_run or rule["channel"] != "webhook":
                print(f"{rule['name']}: {message}")
                sent += 1
                continue
            send_webhook(rule["destination"], message)
            sent += 1
    return sent


def main() -> None:
    parser = argparse.ArgumentParser(description="Send competitor price-drop alerts.")
    parser.add_argument("--threshold-pct", type=float, default=-15.0)
    parser.add_argument("--tenant-id", type=UUID, default=DEFAULT_TENANT_ID)
    parser.add_argument("--use-db-rules", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    if args.use_db_rules:
        sent = dispatch_database_rules(args.dry_run, tenant_id=args.tenant_id)
        if sent == 0:
            print("No database alert rules matched.")
        return

    alerts = load_recent_drop_alerts(args.threshold_pct, tenant_id=args.tenant_id)
    if alerts.empty:
        print("No alerts matched the threshold.")
        return

    webhook_url = os.getenv("ALERT_WEBHOOK_URL")
    for _, row in alerts.iterrows():
        message = format_alert(row)
        if args.dry_run or not webhook_url:
            print(message)
            continue
        send_webhook(webhook_url, message)


if __name__ == "__main__":
    main()
