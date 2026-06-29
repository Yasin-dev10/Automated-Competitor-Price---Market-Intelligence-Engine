from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP


EXCHANGE_RATES_TO_USD = {
    "USD": Decimal("1.00"),
    "EUR": Decimal("1.08"),
    "GBP": Decimal("1.27"),
}


def money_to_usd(amount: Decimal | None, currency: str | None) -> Decimal | None:
    if amount is None:
        return None
    rate = EXCHANGE_RATES_TO_USD.get((currency or "USD").upper())
    if rate is None:
        return None
    return (amount * rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def unit_price(amount: Decimal | None, quantity: Decimal | None) -> Decimal | None:
    if amount is None or quantity is None or quantity == 0:
        return None
    return (amount / quantity).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

