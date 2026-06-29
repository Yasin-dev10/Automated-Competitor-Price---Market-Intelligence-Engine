from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Iterable

import pandas as pd

from scraper.models import ProductSnapshot


@dataclass(frozen=True)
class PriceDelta:
    competitor: str
    product_id: str
    product_name: str
    previous_price: Decimal
    current_price: Decimal
    delta: Decimal
    delta_pct: Decimal


@dataclass(frozen=True)
class StockoutSignal:
    competitor: str
    product_id: str
    product_name: str
    latest_stock_count: int
    average_drop_per_observation: float
    risk: str
    projected_stockout_at: datetime | None = None


def calculate_price_deltas(
    previous: Iterable[ProductSnapshot],
    current: Iterable[ProductSnapshot],
) -> list[PriceDelta]:
    previous_by_key = {
        (item.competitor, item.product_id): item for item in previous
    }
    deltas: list[PriceDelta] = []

    for item in current:
        earlier = previous_by_key.get((item.competitor, item.product_id))
        if earlier is None or earlier.current_price == 0:
            continue
        delta = item.current_price - earlier.current_price
        deltas.append(
            PriceDelta(
                competitor=item.competitor,
                product_id=item.product_id,
                product_name=item.product_name,
                previous_price=earlier.current_price,
                current_price=item.current_price,
                delta=delta,
                delta_pct=(delta / earlier.current_price) * Decimal("100"),
            )
        )

    return deltas


def find_price_drop_alerts(
    deltas: Iterable[PriceDelta],
    threshold_pct: Decimal = Decimal("-10"),
) -> list[PriceDelta]:
    return [delta for delta in deltas if delta.delta_pct <= threshold_pct]


def predict_stockout(
    history: Iterable[ProductSnapshot],
    min_observations: int = 3,
) -> list[StockoutSignal]:
    grouped: dict[tuple[str, str], list[ProductSnapshot]] = {}
    for item in history:
        if item.stock_count is None:
            continue
        grouped.setdefault((item.competitor, item.product_id), []).append(item)

    signals: list[StockoutSignal] = []
    for items in grouped.values():
        ordered = sorted(items, key=lambda item: item.scraped_at)
        if len(ordered) < min_observations:
            continue

        drops = [
            ordered[index - 1].stock_count - ordered[index].stock_count
            for index in range(1, len(ordered))
            if ordered[index - 1].stock_count is not None
            and ordered[index].stock_count is not None
        ]
        positive_drops = [drop for drop in drops if drop > 0]
        if not positive_drops:
            continue

        avg_drop = sum(positive_drops) / len(positive_drops)
        latest = ordered[-1]
        if latest.stock_count is None:
            continue

        projected_stockout_at = None
        if avg_drop > 0:
            projected_stockout_at = latest.scraped_at + timedelta(
                days=latest.stock_count / avg_drop
            )

        if latest.stock_count <= avg_drop:
            risk = "High"
        elif latest.stock_count <= avg_drop * 2:
            risk = "Medium"
        else:
            risk = "Low"

        if risk != "Low":
            signals.append(
                StockoutSignal(
                    competitor=latest.competitor,
                    product_id=latest.product_id,
                    product_name=latest.product_name,
                    latest_stock_count=latest.stock_count,
                    average_drop_per_observation=avg_drop,
                    risk=risk,
                    projected_stockout_at=projected_stockout_at,
                )
            )

    return signals


def calculate_market_position(
    latest_prices: pd.DataFrame,
    target_competitor: str | None = None,
) -> pd.DataFrame:
    if latest_prices.empty:
        return latest_prices.copy()

    price_col = (
        "current_price_usd"
        if "current_price_usd" in latest_prices.columns
        else "current_price"
    )
    frame = latest_prices.copy()
    frame["market_avg_price"] = frame.groupby("product_id")[price_col].transform("mean")
    frame["market_position_delta"] = frame[price_col] - frame["market_avg_price"]
    frame["market_position_pct"] = (
        frame["market_position_delta"] / frame["market_avg_price"] * 100
    ).round(2)
    frame["market_position"] = frame["market_position_pct"].apply(
        lambda value: "Below market" if value < 0 else "Above market" if value > 0 else "At market"
    )
    if target_competitor:
        frame = frame[frame["competitor"] == target_competitor]
    return frame.sort_values(["product_id", "market_position_pct"])


def detect_markdowns(latest_prices: pd.DataFrame) -> pd.DataFrame:
    if latest_prices.empty or "original_price" not in latest_prices.columns:
        return pd.DataFrame()

    frame = latest_prices.copy()
    frame = frame[
        frame["original_price"].notna()
        & (frame["original_price"] > frame["current_price"])
    ].copy()
    if frame.empty:
        return frame

    frame["markdown_amount"] = frame["original_price"] - frame["current_price"]
    frame["markdown_pct"] = (
        frame["markdown_amount"] / frame["original_price"] * 100
    ).round(2)
    return frame.sort_values("markdown_pct", ascending=False)


def project_stockouts(history: pd.DataFrame, min_observations: int = 3) -> pd.DataFrame:
    if history.empty or "stock_count" not in history.columns:
        return pd.DataFrame()

    rows: list[dict] = []
    frame = history.dropna(subset=["stock_count"]).copy()
    if frame.empty:
        return pd.DataFrame()
    frame["scraped_at"] = pd.to_datetime(frame["scraped_at"], utc=True)

    for (competitor, product_id), group in frame.groupby(["competitor", "product_id"]):
        ordered = group.sort_values("scraped_at")
        if len(ordered) < min_observations:
            continue
        first = ordered.iloc[0]
        latest = ordered.iloc[-1]
        elapsed_days = max(
            (latest["scraped_at"] - first["scraped_at"]).total_seconds() / 86400,
            0.0001,
        )
        velocity_per_day = (first["stock_count"] - latest["stock_count"]) / elapsed_days
        if velocity_per_day <= 0:
            continue
        days_to_zero = latest["stock_count"] / velocity_per_day
        projected_at = latest["scraped_at"] + pd.to_timedelta(days_to_zero, unit="D")
        rows.append(
            {
                "competitor": competitor,
                "product_id": product_id,
                "product_name": latest["product_name"],
                "latest_stock_count": int(latest["stock_count"]),
                "velocity_per_day": round(float(velocity_per_day), 2),
                "projected_stockout_at": projected_at,
                "risk": "High" if days_to_zero <= 2 else "Medium" if days_to_zero <= 7 else "Low",
            }
        )

    return pd.DataFrame(rows).sort_values("projected_stockout_at") if rows else pd.DataFrame()


def build_deals_threat_feed(
    matrix: pd.DataFrame,
    alerts: pd.DataFrame,
    stockouts: pd.DataFrame,
    target_competitor: str | None = None,
) -> pd.DataFrame:
    rows: list[dict] = []
    market = calculate_market_position(matrix)
    if target_competitor and not market.empty:
        target_rows = market[market["competitor"] == target_competitor]
        for _, row in target_rows.iterrows():
            if row["market_position_pct"] < -5:
                rows.append(
                    {
                        "priority": "Opportunity",
                        "product_id": row["product_id"],
                        "product_name": row["product_name"],
                        "competitor": row["competitor"],
                        "signal": "Room to raise price",
                        "detail": f"{abs(row['market_position_pct']):.1f}% below market average",
                    }
                )
    elif not market.empty:
        cheapest = market.loc[market.groupby("product_id")["current_price"].idxmin()]
        for _, row in cheapest.iterrows():
            rows.append(
                {
                    "priority": "Threat",
                    "product_id": row["product_id"],
                    "product_name": row["product_name"],
                    "competitor": row["competitor"],
                    "signal": "Lowest market price",
                    "detail": f"{row['market_position_pct']:.1f}% vs market average",
                }
            )

    for _, row in alerts.iterrows():
        rows.append(
            {
                "priority": "Threat",
                "product_id": row["product_id"],
                "product_name": row["product_name"],
                "competitor": row["competitor"],
                "signal": "Price cut alert",
                "detail": f"{row['price_delta_pct']:.1f}% in last 48h",
            }
        )

    for _, row in stockouts.iterrows():
        if row.get("risk") in ("High", "Medium"):
            rows.append(
                {
                    "priority": "Opportunity",
                    "product_id": row["product_id"],
                    "product_name": row["product_name"],
                    "competitor": row["competitor"],
                    "signal": "Competitor stockout risk",
                    "detail": f"{row['risk']} risk by {row['projected_stockout_at']}",
                }
            )

    return pd.DataFrame(rows)
