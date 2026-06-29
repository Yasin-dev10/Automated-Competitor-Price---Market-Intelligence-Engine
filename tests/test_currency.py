from decimal import Decimal

from scraper.currency import money_to_usd, unit_price


def test_money_to_usd_uses_configured_rates() -> None:
    assert money_to_usd(Decimal("10.00"), "EUR") == Decimal("10.80")
    assert money_to_usd(Decimal("10.00"), "GBP") == Decimal("12.70")


def test_unit_price_handles_normalized_amounts() -> None:
    assert unit_price(Decimal("24.00"), Decimal("6")) == Decimal("4.00")
