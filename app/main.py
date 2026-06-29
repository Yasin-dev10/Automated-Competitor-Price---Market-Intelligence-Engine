from __future__ import annotations

import altair as alt
import pandas as pd
import streamlit as st

from app.db import load_latest_matrix, load_price_history, load_recent_drop_alerts
from scraper.analytics import (
    build_deals_threat_feed,
    calculate_market_position,
    detect_markdowns,
    project_stockouts,
)


st.set_page_config(
    page_title="Competitor Price Intelligence",
    layout="wide",
)


@st.cache_data(ttl=60)
def get_dashboard_data(
    days: int,
    alert_threshold_pct: float,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    return (
        load_latest_matrix(),
        load_price_history(days),
        load_recent_drop_alerts(alert_threshold_pct),
    )


def render_kpis(matrix: pd.DataFrame, history: pd.DataFrame, alerts: pd.DataFrame) -> None:
    competitor_count = matrix["competitor"].nunique() if not matrix.empty else 0
    product_count = matrix["product_id"].nunique() if not matrix.empty else 0
    latest_scrape = (
        pd.to_datetime(history["scraped_at"]).max().strftime("%Y-%m-%d %H:%M UTC")
        if not history.empty
        else "No data"
    )

    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Competitors", competitor_count)
    col2.metric("Products", product_count)
    col3.metric("48h price-drop alerts", len(alerts))
    col4.metric("Latest scrape", latest_scrape)


def render_market_position(matrix: pd.DataFrame, target_competitor: str | None) -> None:
    st.subheader("Market Position Index")
    market = calculate_market_position(matrix, target_competitor)
    if market.empty:
        st.info("No price data available for market indexing yet.")
        return

    st.dataframe(
        market[
            [
                "product_id",
                "product_name",
                "competitor",
                "current_price",
                "market_avg_price",
                "market_position_delta",
                "market_position_pct",
                "market_position",
            ]
        ],
        use_container_width=True,
        hide_index=True,
    )


def render_price_trends(history: pd.DataFrame, selected_products: list[str]) -> None:
    st.subheader("Price Trends")
    if history.empty:
        st.info("No historical price rows found yet.")
        return

    chart_data = history[history["product_id"].isin(selected_products)]
    if chart_data.empty:
        st.info("Select at least one product to show its trend.")
        return

    chart_data = chart_data.assign(
        series=chart_data["competitor"] + " - " + chart_data["product_id"]
    )
    chart = (
        alt.Chart(chart_data)
        .mark_line(point=True)
        .encode(
            x=alt.X("scraped_at:T", title="Scraped at"),
            y=alt.Y("current_price:Q", title="Price"),
            color=alt.Color("series:N", title="Competitor / SKU"),
            tooltip=[
                "competitor",
                "product_id",
                "product_name",
                alt.Tooltip("current_price:Q", format=",.2f"),
                "currency",
                "availability",
                "stock_count",
                "scraped_at:T",
            ],
        )
        .properties(height=380)
    )
    st.altair_chart(chart, use_container_width=True)


def render_price_matrix(matrix: pd.DataFrame) -> None:
    st.subheader("Price Comparison Matrix")
    if matrix.empty:
        st.info("No latest price rows found yet.")
        return

    view = matrix.copy()
    cheapest = view.groupby("product_id")["current_price"].transform("min")
    highest = view.groupby("product_id")["current_price"].transform("max")
    view["position"] = [
        "Cheapest" if price == min_price else ""
        for price, min_price in zip(view["current_price"], cheapest)
    ]
    view.loc[view["current_price"] == highest, "position"] = "Highest"

    display_columns = [
        "position",
        "product_id",
        "product_name",
        "competitor",
        "current_price",
        "original_price",
        "currency",
        "current_price_usd",
        "normalized_unit_price_usd",
        "unit_quantity",
        "unit_label",
        "availability",
        "stock_count",
        "scraped_at",
    ]

    def highlight_position(row: pd.Series) -> list[str]:
        if row["position"] == "Cheapest":
            return ["background-color: #d1fae5"] * len(row)
        if row["position"] == "Highest":
            return ["background-color: #fee2e2"] * len(row)
        return [""] * len(row)

    st.dataframe(
        view[display_columns].style.apply(highlight_position, axis=1),
        use_container_width=True,
        hide_index=True,
    )


def render_alerts(alerts: pd.DataFrame) -> None:
    st.subheader("Smart Alerts")
    if alerts.empty:
        st.success("No competitor price drops greater than 10% in the last 48 hours.")
        return

    st.dataframe(
        alerts[
            [
                "competitor",
                "product_id",
                "product_name",
                "previous_price",
                "current_price",
                "price_delta",
                "price_delta_pct",
                "currency",
                "scraped_at",
            ]
        ],
        use_container_width=True,
        hide_index=True,
    )


def render_markdowns(markdowns: pd.DataFrame) -> None:
    st.subheader("Promotion & Markdown Detection")
    if markdowns.empty:
        st.info("No active markdowns detected.")
        return
    st.dataframe(
        markdowns[
            [
                "competitor",
                "product_id",
                "product_name",
                "current_price",
                "original_price",
                "markdown_amount",
                "markdown_pct",
                "scraped_at",
            ]
        ],
        use_container_width=True,
        hide_index=True,
    )


def render_stockouts(stockouts: pd.DataFrame) -> None:
    st.subheader("Predictive Stockout Modeling")
    if stockouts.empty:
        st.info("Need at least three stock observations per competitor/SKU to project stockout dates.")
        return
    st.dataframe(
        stockouts[
            [
                "risk",
                "competitor",
                "product_id",
                "product_name",
                "latest_stock_count",
                "velocity_per_day",
                "projected_stockout_at",
            ]
        ],
        use_container_width=True,
        hide_index=True,
    )


def render_deals_threat_feed(feed: pd.DataFrame) -> None:
    st.subheader("Deals & Threat Feed")
    if feed.empty:
        st.success("No priority deal or threat signals right now.")
        return
    st.dataframe(feed, use_container_width=True, hide_index=True)


def main() -> None:
    st.title("Competitor Price Intelligence")

    with st.sidebar:
        st.header("Filters")
        days = st.select_slider("Timeline window", options=[30, 60, 90, 180], value=30)
        alert_threshold_pct = st.slider(
            "Alert threshold (%)",
            min_value=-50,
            max_value=-5,
            value=-10,
            step=1,
        )
        refresh = st.button("Refresh data")
        if refresh:
            st.cache_data.clear()

    try:
        matrix, history, alerts = get_dashboard_data(days, float(alert_threshold_pct))
    except Exception as exc:
        st.error(f"Could not load dashboard data: {exc}")
        st.stop()

    competitors = sorted(matrix["competitor"].dropna().unique().tolist()) if not matrix.empty else []
    target_competitor = st.sidebar.selectbox(
        "Target business",
        ["Market average"] + competitors,
        index=0,
    )
    selected_target = None if target_competitor == "Market average" else target_competitor

    render_kpis(matrix, history, alerts)

    products = sorted(history["product_id"].dropna().unique().tolist()) if not history.empty else []
    default_products = products[:5]
    selected_products = st.multiselect(
        "Products",
        products,
        default=default_products,
        label_visibility="collapsed",
    )

    markdowns = detect_markdowns(matrix)
    stockouts = project_stockouts(history)
    feed = build_deals_threat_feed(matrix, alerts, stockouts, selected_target)

    overview_tab, matrix_tab, timeline_tab, intelligence_tab = st.tabs(
        ["Overview", "Competitor Matrix", "Price Timeline", "Deals & Threats"]
    )
    with overview_tab:
        render_market_position(matrix, selected_target)
        render_markdowns(markdowns)
    with matrix_tab:
        render_price_matrix(matrix)
    with timeline_tab:
        render_price_trends(history, selected_products)
    with intelligence_tab:
        render_deals_threat_feed(feed)
        render_alerts(alerts)
        render_stockouts(stockouts)


if __name__ == "__main__":
    main()
