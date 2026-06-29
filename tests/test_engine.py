from decimal import Decimal

from scraper.engine import (
    extract_product_cards,
    normalize_availability,
    parse_unit_info,
    parse_price,
    parse_product_cards,
    parse_stock_count,
)
from scraper.models import Availability, TargetConfig


def test_parse_price_detects_currency_and_value() -> None:
    price, currency = parse_price("$1,249.99")

    assert price == Decimal("1249.99")
    assert currency == "USD"


def test_parse_price_detects_currency_codes_and_symbols() -> None:
    euro_price, euro_currency = parse_price("EUR 19.99")
    pound_price, pound_currency = parse_price("\u00a312.50")

    assert euro_price == Decimal("19.99")
    assert euro_currency == "EUR"
    assert pound_price == Decimal("12.50")
    assert pound_currency == "GBP"


def test_parse_unit_info_normalizes_pack_sizes() -> None:
    quantity, label = parse_unit_info("$24.00", "Premium filters 6 pack")

    assert quantity == Decimal("6")
    assert label == "pack"


def test_parse_stock_count_extracts_visible_quantity() -> None:
    assert parse_stock_count("Only 17 left") == 17
    assert parse_stock_count("In stock") is None


def test_normalize_availability() -> None:
    assert normalize_availability("Ships today") == Availability.IN_STOCK
    assert normalize_availability("Low inventory") == Availability.LOW_STOCK
    assert normalize_availability("Sold out") == Availability.OUT_OF_STOCK


def test_parse_product_cards_validates_expected_shape() -> None:
    html = """
    <article data-product-card>
      <a href="/p/sku-1">
        <h2 data-product-name>Widget Pro</h2>
      </a>
      <span data-product-id>SKU-1</span>
      <span data-current-price>$99.50</span>
      <span data-original-price>$120.00</span>
      <span data-availability>In Stock</span>
      <span data-stock-count>21 available</span>
    </article>
    """
    target = TargetConfig(competitor="Demo", url="https://shop.example/catalog")

    snapshots = parse_product_cards(html, target)

    assert len(snapshots) == 1
    assert snapshots[0].competitor == "Demo"
    assert snapshots[0].product_id == "SKU-1"
    assert snapshots[0].current_price == Decimal("99.50")
    assert snapshots[0].original_price == Decimal("120.00")
    assert snapshots[0].currency == "USD"
    assert snapshots[0].availability == "In Stock"
    assert snapshots[0].stock_count == 21
    assert str(snapshots[0].product_url) == "https://shop.example/p/sku-1"


def test_parse_product_cards_uses_prioritized_selector_fallbacks() -> None:
    html = """
    <article data-product-card>
      <meta itemprop="name" content="Fallback Widget">
      <meta itemprop="sku" content="SKU-FALLBACK">
      <meta itemprop="price" content="74.25">
      <link itemprop="availability" href="https://schema.org/InStock">
    </article>
    """
    target = TargetConfig(
        competitor="Demo",
        url="https://shop.example/catalog",
        name_selectors=[".missing-name", "meta[itemprop='name']"],
        product_id_selectors=[".missing-sku", "meta[itemprop='sku']"],
        current_price_selectors=[".missing-price", "meta[itemprop='price']"],
        availability_selectors=[".missing-availability", "link[itemprop='availability']"],
    )

    snapshots = parse_product_cards(html, target)

    assert len(snapshots) == 1
    assert snapshots[0].product_name == "Fallback Widget"
    assert snapshots[0].product_id == "SKU-FALLBACK"
    assert snapshots[0].current_price == Decimal("74.25")
    assert snapshots[0].availability == "In Stock"


def test_extract_product_cards_reports_broken_records() -> None:
    html = """
    <article data-product-card>
      <h2 data-product-name>Quote Only Widget</h2>
      <span data-product-id>SKU-BROKEN</span>
      <span data-current-price>Contact Us</span>
    </article>
    """
    target = TargetConfig(competitor="Demo", url="https://shop.example/catalog")

    result = extract_product_cards(html, target)

    assert result.snapshots == []
    assert len(result.broken_records) == 1
    assert "Price could not be parsed" in result.broken_records[0].reason
    assert result.broken_records[0].raw_fields["current_price"] == "Contact Us"
