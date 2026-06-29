from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pandas as pd

from scraper.analytics import (
    build_deals_threat_feed,
    calculate_price_deltas,
    calculate_market_position,
    detect_markdowns,
    find_price_drop_alerts,
    project_stockouts,
    predict_stockout,
)
from scraper.models import ProductSnapshot


def snapshot(
    price: str,
    stock_count: int | None = None,
    scraped_at: datetime | None = None,
) -> ProductSnapshot:
    return ProductSnapshot(
        competitor="Demo",
        product_name="Widget",
        product_id="SKU-1",
        current_price=Decimal(price),
        stock_count=stock_count,
        scraped_at=scraped_at or datetime.now(timezone.utc),
    )


def test_price_drop_alert_threshold() -> None:
    deltas = calculate_price_deltas([snapshot("100")], [snapshot("84")])
    alerts = find_price_drop_alerts(deltas, threshold_pct=Decimal("-10"))

    assert len(alerts) == 1
    assert alerts[0].delta == Decimal("-16")
    assert alerts[0].delta_pct == Decimal("-16.00")


def test_stockout_predictor_flags_declining_inventory() -> None:
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    history = [
        snapshot("10", stock_count=50, scraped_at=start),
        snapshot("10", stock_count=30, scraped_at=start + timedelta(days=1)),
        snapshot("10", stock_count=10, scraped_at=start + timedelta(days=2)),
    ]

    signals = predict_stockout(history)

    assert len(signals) == 1
    assert signals[0].risk == "High"
    assert signals[0].latest_stock_count == 10
    assert signals[0].projected_stockout_at is not None


def test_market_position_indexes_against_product_average() -> None:
    frame = pd.DataFrame(
        [
            {"competitor": "A", "product_id": "SKU-1", "product_name": "Widget", "current_price": 80.0},
            {"competitor": "B", "product_id": "SKU-1", "product_name": "Widget", "current_price": 120.0},
        ]
    )

    market = calculate_market_position(frame)

    below = market[market["competitor"] == "A"].iloc[0]
    assert below["market_avg_price"] == 100.0
    assert below["market_position_delta"] == -20.0
    assert below["market_position_pct"] == -20.0


def test_detect_markdowns_flags_promotions() -> None:
    frame = pd.DataFrame(
        [
            {
                "competitor": "A",
                "product_id": "SKU-1",
                "product_name": "Widget",
                "current_price": 75.0,
                "original_price": 100.0,
                "scraped_at": "2026-01-01",
            }
        ]
    )

    markdowns = detect_markdowns(frame)

    assert len(markdowns) == 1
    assert markdowns.iloc[0]["markdown_pct"] == 25.0


def test_project_stockouts_estimates_date_from_velocity() -> None:
    start = pd.Timestamp("2026-01-01T00:00:00Z")
    frame = pd.DataFrame(
        [
            {"competitor": "A", "product_id": "SKU-1", "product_name": "Widget", "stock_count": 100, "scraped_at": start},
            {"competitor": "A", "product_id": "SKU-1", "product_name": "Widget", "stock_count": 70, "scraped_at": start + pd.Timedelta(1, unit="D")},
            {"competitor": "A", "product_id": "SKU-1", "product_name": "Widget", "stock_count": 40, "scraped_at": start + pd.Timedelta(2, unit="D")},
        ]
    )

    stockouts = project_stockouts(frame)

    assert len(stockouts) == 1
    assert stockouts.iloc[0]["velocity_per_day"] == 30.0
    assert stockouts.iloc[0]["risk"] == "High"


def test_deals_threat_feed_includes_price_cut_alerts() -> None:
    matrix = pd.DataFrame(
        [
            {"competitor": "A", "product_id": "SKU-1", "product_name": "Widget", "current_price": 80.0},
            {"competitor": "B", "product_id": "SKU-1", "product_name": "Widget", "current_price": 120.0},
        ]
    )
    alerts = pd.DataFrame(
        [
            {
                "competitor": "A",
                "product_id": "SKU-1",
                "product_name": "Widget",
                "price_delta_pct": -15.0,
            }
        ]
    )

    feed = build_deals_threat_feed(matrix, alerts, pd.DataFrame())

    assert "Price cut alert" in feed["signal"].tolist()
