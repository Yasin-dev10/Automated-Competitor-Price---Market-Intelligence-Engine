from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

from scraper.models import Availability, ProductSnapshot
from scraper.storage import get_connection, insert_price_snapshots


def snapshots() -> list[ProductSnapshot]:
    now = datetime.now(timezone.utc)
    rows: list[ProductSnapshot] = []
    products = [
        ("SKU-1001", "Acme Noise Canceling Headphones", Decimal("219.99")),
        ("SKU-1002", "Acme Smart Speaker Mini", Decimal("59.99")),
        ("SKU-1003", "Acme 4K Action Camera", Decimal("149.99")),
    ]
    competitor_prices = {
        "Demo Shop": [Decimal("1.00"), Decimal("0.96"), Decimal("0.92")],
        "Market Hub": [Decimal("1.03"), Decimal("0.92"), Decimal("0.78")],
        "Value Cart": [Decimal("0.98"), Decimal("0.90"), Decimal("0.84")],
    }
    competitor_stocks = {
        "Demo Shop": [80, 76, 72],
        "Market Hub": [100, 70, 40],
        "Value Cart": [45, 30, 15],
    }

    for product_index, (product_id, product_name, base_price) in enumerate(products):
        for competitor, multipliers in competitor_prices.items():
            for day_index, multiplier in enumerate(multipliers):
                scraped_at = now - timedelta(days=2 - day_index)
                current_price = (base_price * multiplier).quantize(Decimal("0.01"))
                original_price = (base_price * Decimal("1.12")).quantize(Decimal("0.01"))
                rows.append(
                    ProductSnapshot(
                        competitor=competitor,
                        product_id=product_id,
                        product_name=product_name,
                        current_price=current_price,
                        original_price=original_price,
                        currency="USD",
                        availability=Availability.IN_STOCK,
                        stock_count=max(0, competitor_stocks[competitor][day_index] - product_index * 5),
                        scraped_at=scraped_at,
                    )
                )
    return rows


def main() -> None:
    with get_connection() as conn:
        count = insert_price_snapshots(conn, snapshots())
        conn.commit()
    print(f"Seeded or updated {count} demo intelligence rows.")


if __name__ == "__main__":
    main()

