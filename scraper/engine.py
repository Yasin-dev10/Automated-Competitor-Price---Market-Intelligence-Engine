from __future__ import annotations

import argparse
import asyncio
import json
import random
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from urllib.parse import urljoin

from bs4 import BeautifulSoup
from playwright.async_api import Page, async_playwright
from pydantic import ValidationError

from scraper.models import (
    Availability,
    BrokenProductRecord,
    ProductSnapshot,
    RawScrapeRecord,
    TargetConfig,
)
from scraper.settings import get_settings
from scraper.storage import get_connection, insert_price_snapshots, insert_raw_record

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:126.0) "
    "Gecko/20100101 Firefox/126.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 13_6) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/17.0 Safari/605.1.15",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14.5; rv:126.0) "
    "Gecko/20100101 Firefox/126.0",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64; rv:126.0) Gecko/20100101 Firefox/126.0",
]

CURRENCY_SYMBOLS = {
    "$": "USD",
    "€": "EUR",
    "£": "GBP",
}


@dataclass(frozen=True)
class ExtractionResult:
    snapshots: list[ProductSnapshot]
    broken_records: list[BrokenProductRecord]


CURRENCY_SYMBOLS.update({"\u20ac": "EUR", "\u00a3": "GBP"})


async def human_jitter(min_seconds: float, max_seconds: float) -> None:
    await asyncio.sleep(random.uniform(min_seconds, max_seconds))


def parse_price(value: str | None) -> tuple[Decimal | None, str | None]:
    if not value:
        return None, None

    currency = next(
        (code for symbol, code in CURRENCY_SYMBOLS.items() if symbol in value),
        None,
    )
    if currency is None:
        upper_value = value.upper()
        currency = next(
            (code for code in ("USD", "EUR", "GBP") if code in upper_value),
            None,
        )
    match = re.search(r"(\d+(?:[,.]\d{3})*(?:[,.]\d{2})?|\d+)", value)
    if not match:
        return None, currency

    normalized = match.group(1).replace(",", "")
    return Decimal(normalized), currency


def parse_unit_info(*values: str | None) -> tuple[Decimal, str]:
    joined = " ".join(value for value in values if value).lower()
    if not joined:
        return Decimal("1"), "each"

    per_match = re.search(r"(?:/|per)\s*(kg|g|lb|oz|l|ml|unit|item|piece)", joined)
    if per_match:
        return Decimal("1"), per_match.group(1)

    pack_match = re.search(r"(\d+(?:\.\d+)?)\s*[- ]?(pack|pcs|pieces|count|ct)", joined)
    if pack_match:
        return Decimal(pack_match.group(1)), pack_match.group(2)

    weight_match = re.search(r"(\d+(?:\.\d+)?)\s*(kg|g|lb|oz|l|ml)\b", joined)
    if weight_match:
        return Decimal(weight_match.group(1)), weight_match.group(2)

    return Decimal("1"), "each"


def parse_stock_count(value: str | None) -> int | None:
    if not value:
        return None
    match = re.search(r"\d+", value.replace(",", ""))
    return int(match.group(0)) if match else None


def normalize_availability(value: str | None) -> Availability:
    if not value:
        return Availability.UNKNOWN

    normalized = value.strip().lower()
    compact = re.sub(r"[^a-z]", "", normalized)
    if any(token in normalized for token in ("out", "sold", "unavailable")) or "outofstock" in compact:
        return Availability.OUT_OF_STOCK
    if any(token in normalized for token in ("low", "limited", "few")):
        return Availability.LOW_STOCK
    if any(token in normalized for token in ("in stock", "available", "ships")) or "instock" in compact:
        return Availability.IN_STOCK
    return Availability.UNKNOWN


def _selector_engine(selector: str) -> tuple[str, str]:
    if selector.startswith("css="):
        return "css", selector.removeprefix("css=")
    if selector.startswith("xpath=") or selector.startswith("//") or selector.startswith("(//"):
        return "xpath", selector.removeprefix("xpath=")
    return "css", selector


def _text_or_attr(card, selector: str | None, fallback_attrs: tuple[str, ...] = ()) -> str | None:
    if not selector:
        return None
    engine, resolved_selector = _selector_engine(selector)
    if engine == "xpath":
        return None
    element = card.select_one(resolved_selector)
    if element is None:
        return None
    text = element.get_text(" ", strip=True)
    if text:
        return text
    for attr in ("content", "value", "href", *fallback_attrs):
        if element.has_attr(attr):
            return str(element[attr])
    return None


def _select_cards(soup: BeautifulSoup, target: TargetConfig) -> list:
    cards = []
    seen: set[int] = set()
    for selector in target.product_card_selectors:
        engine, resolved_selector = _selector_engine(selector)
        if engine == "xpath":
            continue
        for card in soup.select(resolved_selector):
            identity = id(card)
            if identity not in seen:
                cards.append(card)
                seen.add(identity)
    return cards


def _first_text_or_attr(
    card,
    selectors: list[str],
    fallback_attrs: tuple[str, ...] = (),
) -> tuple[str | None, str | None]:
    for selector in selectors:
        value = _text_or_attr(card, selector, fallback_attrs=fallback_attrs)
        if value:
            return value, selector
    return None, None


def extract_product_cards(
    html: str,
    target: TargetConfig,
    scraped_at: datetime | None = None,
) -> ExtractionResult:
    scraped_at = scraped_at or datetime.now(timezone.utc)
    soup = BeautifulSoup(html, "html.parser")
    cards = _select_cards(soup, target)
    snapshots: list[ProductSnapshot] = []
    broken_records: list[BrokenProductRecord] = []

    for card in cards:
        raw_price, price_selector = _first_text_or_attr(
            card,
            target.current_price_selectors,
        )
        current_price, current_currency = parse_price(raw_price)
        raw_original_price, original_price_selector = _first_text_or_attr(
            card,
            target.original_price_selectors,
        )
        original_price, original_currency = parse_price(
            raw_original_price
        )

        product_name, name_selector = _first_text_or_attr(card, target.name_selectors)
        product_id, product_id_selector = _first_text_or_attr(
            card,
            target.product_id_selectors,
            fallback_attrs=("data-product-id", "data-sku", "sku"),
        )
        availability_text, availability_selector = _first_text_or_attr(
            card,
            target.availability_selectors,
        )
        stock_count_text, stock_count_selector = _first_text_or_attr(
            card,
            target.stock_count_selectors,
        )

        raw_fields = {
            "product_name": product_name,
            "product_id": product_id,
            "current_price": raw_price,
            "original_price": raw_original_price,
            "availability": availability_text,
            "stock_count": stock_count_text,
        }
        unit_quantity, unit_label = parse_unit_info(
            raw_price,
            raw_original_price,
            product_name,
        )
        selector_matches = {
            "product_name": name_selector,
            "product_id": product_id_selector,
            "current_price": price_selector,
            "original_price": original_price_selector,
            "availability": availability_selector,
            "stock_count": stock_count_selector,
        }

        if current_price is None:
            broken_records.append(
                BrokenProductRecord(
                    tenant_id=target.tenant_id,
                    competitor=target.competitor,
                    source_url=target.url,
                    scraped_at=scraped_at,
                    reason=f"Price could not be parsed from {raw_price!r}.",
                    raw_fields=raw_fields,
                    selector_matches=selector_matches,
                )
            )
            continue

        link = card.select_one("a[href]")
        product_url = urljoin(target.url, link["href"]) if link else None

        payload = {
            "tenant_id": target.tenant_id,
            "competitor": target.competitor,
            "product_name": product_name,
            "product_id": product_id,
            "current_price": current_price,
            "original_price": original_price,
            "currency": current_currency or original_currency or "USD",
            "availability": normalize_availability(
                availability_text
            ),
            "stock_count": parse_stock_count(
                stock_count_text
            ),
            "unit_quantity": unit_quantity,
            "unit_label": unit_label,
            "product_url": product_url,
            "scraped_at": scraped_at,
        }

        try:
            snapshots.append(ProductSnapshot.model_validate(payload))
        except ValidationError as exc:
            broken_records.append(
                BrokenProductRecord(
                    tenant_id=target.tenant_id,
                    competitor=target.competitor,
                    source_url=target.url,
                    scraped_at=scraped_at,
                    reason=str(exc),
                    raw_fields=raw_fields,
                    selector_matches=selector_matches,
                )
            )

    return ExtractionResult(snapshots=snapshots, broken_records=broken_records)


def parse_product_cards(
    html: str,
    target: TargetConfig,
    scraped_at: datetime | None = None,
) -> list[ProductSnapshot]:
    return extract_product_cards(html, target, scraped_at=scraped_at).snapshots


async def _wait_for_product_grid(page: Page, target: TargetConfig) -> None:
    for selector in target.product_card_selectors:
        try:
            await page.locator(selector).first.wait_for(timeout=5_000)
            return
        except Exception:
            continue


async def _goto_with_retries(page: Page, url: str) -> tuple[str, int | None]:
    settings = get_settings()
    last_status: int | None = None

    for attempt in range(1, settings.scrape_max_retries + 1):
        response = await page.goto(url, wait_until="networkidle", timeout=settings.request_timeout_ms)
        last_status = response.status if response else None
        if last_status not in (429, 503):
            return await page.content(), last_status

        delay = min(random.uniform(settings.scrape_min_delay_seconds, settings.scrape_max_delay_seconds) * attempt, 30)
        await asyncio.sleep(delay)

    return await page.content(), last_status


async def _scroll_lazy_loaded_grid(page: Page, target: TargetConfig) -> None:
    previous_height = 0
    stable_rounds = 0
    for _ in range(target.max_scroll_rounds):
        current_height = await page.evaluate("document.body.scrollHeight")
        if current_height == previous_height:
            stable_rounds += 1
        else:
            stable_rounds = 0
        if stable_rounds >= 2:
            break

        await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        await human_jitter(target.scroll_pause_min_seconds, target.scroll_pause_max_seconds)
        previous_height = current_height


async def scrape_target(target: TargetConfig) -> tuple[RawScrapeRecord, list[ProductSnapshot]]:
    settings = get_settings()
    user_agent = random.choice(USER_AGENTS)
    scraped_at = datetime.now(timezone.utc)

    await human_jitter(settings.scrape_min_delay_seconds, settings.scrape_max_delay_seconds)

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=settings.headless)
        context = await browser.new_context(
            user_agent=user_agent,
            viewport={"width": random.choice([1280, 1366, 1440]), "height": random.choice([720, 768, 900])},
            locale="en-US",
        )
        page = await context.new_page()
        html, status = await _goto_with_retries(page, target.url)
        await _wait_for_product_grid(page, target)
        await _scroll_lazy_loaded_grid(page, target)
        html = await page.content()
        await browser.close()

    extraction = extract_product_cards(html, target, scraped_at=scraped_at)
    snapshots = extraction.snapshots
    raw_record = RawScrapeRecord(
        tenant_id=target.tenant_id,
        competitor=target.competitor,
        source_url=target.url,
        http_status=status,
        scraped_at=scraped_at,
        payload={
            "target": target.model_dump(mode="json"),
            "product_count": len(snapshots),
            "broken_record_count": len(extraction.broken_records),
            "products": [item.model_dump(mode="json") for item in snapshots],
            "broken_records": [
                item.model_dump(mode="json") for item in extraction.broken_records
            ],
            "anti_bot": {
                "user_agent": user_agent,
                "jitter_seconds": [
                    target.scroll_pause_min_seconds,
                    target.scroll_pause_max_seconds,
                ],
                "max_scroll_rounds": target.max_scroll_rounds,
            },
        },
    )
    return raw_record, snapshots


def load_targets(path: Path) -> list[TargetConfig]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return [TargetConfig.model_validate(item) for item in data]


async def run_targets(targets: list[TargetConfig], dry_run: bool = False) -> int:
    total = 0
    for target in targets:
        raw_record, snapshots = await scrape_target(target)
        if dry_run:
            print(json.dumps(raw_record.payload, indent=2))
        else:
            with get_connection() as conn:
                raw_id = insert_raw_record(conn, raw_record)
                total += insert_price_snapshots(conn, snapshots, raw_scrape_id=raw_id)
                conn.commit()
    return total


def run_html_file(target: TargetConfig, html_file: Path, dry_run: bool = True) -> int:
    scraped_at = datetime.now(timezone.utc)
    html = html_file.read_text(encoding="utf-8")
    extraction = extract_product_cards(html, target, scraped_at=scraped_at)
    snapshots = extraction.snapshots
    raw_record = RawScrapeRecord(
        tenant_id=target.tenant_id,
        competitor=target.competitor,
        source_url=target.url,
        scraped_at=scraped_at,
        payload={
            "target": target.model_dump(mode="json"),
            "product_count": len(snapshots),
            "broken_record_count": len(extraction.broken_records),
            "products": [item.model_dump(mode="json") for item in snapshots],
            "broken_records": [
                item.model_dump(mode="json") for item in extraction.broken_records
            ],
        },
    )

    if dry_run:
        print(json.dumps(raw_record.payload, indent=2))
    else:
        with get_connection() as conn:
            raw_id = insert_raw_record(conn, raw_record)
            insert_price_snapshots(conn, snapshots, raw_scrape_id=raw_id)
            conn.commit()

    return len(snapshots)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Scrape competitor product prices.")
    parser.add_argument(
        "--targets",
        type=Path,
        default=Path("config/targets.example.json"),
        help="JSON file containing target scraper configs.",
    )
    parser.add_argument(
        "--html-file",
        type=Path,
        help="Parse a local HTML file with the first target config instead of launching Playwright.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print extracted payloads instead of writing to PostgreSQL.",
    )
    return parser


def main() -> None:
    args = build_parser().parse_args()
    targets = load_targets(args.targets)
    if args.html_file:
        count = run_html_file(targets[0], args.html_file, dry_run=args.dry_run)
    else:
        count = asyncio.run(run_targets(targets, dry_run=args.dry_run))
    print(f"Processed {count} product snapshots.")


if __name__ == "__main__":
    main()
