from datetime import datetime, timezone
from decimal import Decimal
from enum import StrEnum
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator, model_validator

DEFAULT_TENANT_ID = UUID("00000000-0000-0000-0000-000000000001")


class Availability(StrEnum):
    IN_STOCK = "In Stock"
    LOW_STOCK = "Low Stock"
    OUT_OF_STOCK = "Out of Stock"
    UNKNOWN = "Unknown"


class TargetConfig(BaseModel):
    tenant_id: UUID = DEFAULT_TENANT_ID
    competitor: str
    url: str
    product_card_selectors: list[str] = Field(default_factory=lambda: ["[data-product-card]"])
    name_selectors: list[str] = Field(default_factory=lambda: ["[data-product-name]", "meta[itemprop='name']"])
    product_id_selectors: list[str] = Field(default_factory=lambda: ["[data-product-id]", "[data-sku]", "[sku]"])
    current_price_selectors: list[str] = Field(
        default_factory=lambda: [
            "[data-current-price]",
            ".product-price",
            "span[price]",
            "meta[itemprop='price']",
        ]
    )
    original_price_selectors: list[str] = Field(default_factory=lambda: ["[data-original-price]"])
    availability_selectors: list[str] = Field(default_factory=lambda: ["[data-availability]", "link[itemprop='availability']"])
    stock_count_selectors: list[str] = Field(default_factory=lambda: ["[data-stock-count]"])
    max_scroll_rounds: int = Field(default=6, ge=0, le=50)
    scroll_pause_min_seconds: float = Field(default=1.5, ge=0)
    scroll_pause_max_seconds: float = Field(default=4.2, ge=0)

    @model_validator(mode="before")
    @classmethod
    def migrate_legacy_selector_keys(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        legacy_map = {
            "product_card_selector": "product_card_selectors",
            "name_selector": "name_selectors",
            "product_id_selector": "product_id_selectors",
            "current_price_selector": "current_price_selectors",
            "original_price_selector": "original_price_selectors",
            "availability_selector": "availability_selectors",
            "stock_count_selector": "stock_count_selectors",
        }
        migrated = dict(data)
        for old_key, new_key in legacy_map.items():
            if old_key in migrated and new_key not in migrated:
                migrated[new_key] = migrated.pop(old_key)
        return migrated

    @field_validator(
        "product_card_selectors",
        "name_selectors",
        "product_id_selectors",
        "current_price_selectors",
        "original_price_selectors",
        "availability_selectors",
        "stock_count_selectors",
        mode="before",
    )
    @classmethod
    def coerce_selector_list(cls, value: Any) -> list[str]:
        if value is None:
            return []
        if isinstance(value, str):
            return [value]
        return list(value)

    @field_validator("scroll_pause_max_seconds")
    @classmethod
    def validate_scroll_pause_range(cls, value: float, info) -> float:
        min_value = info.data.get("scroll_pause_min_seconds", 0)
        if value < min_value:
            raise ValueError("scroll_pause_max_seconds must be >= scroll_pause_min_seconds")
        return value

    @property
    def product_card_selector(self) -> str:
        return ", ".join(selector for selector in self.product_card_selectors if not selector.startswith("xpath="))

    @property
    def name_selector(self) -> str | None:
        return self.name_selectors[0] if self.name_selectors else None

    @property
    def product_id_selector(self) -> str | None:
        return self.product_id_selectors[0] if self.product_id_selectors else None

    @property
    def current_price_selector(self) -> str | None:
        return self.current_price_selectors[0] if self.current_price_selectors else None

    @property
    def original_price_selector(self) -> str | None:
        return self.original_price_selectors[0] if self.original_price_selectors else None

    @property
    def availability_selector(self) -> str | None:
        return self.availability_selectors[0] if self.availability_selectors else None

    @property
    def stock_count_selector(self) -> str | None:
        return self.stock_count_selectors[0] if self.stock_count_selectors else None


class ProductSnapshot(BaseModel):
    model_config = ConfigDict(use_enum_values=True)

    tenant_id: UUID = DEFAULT_TENANT_ID
    competitor: str = Field(min_length=1)
    product_name: str = Field(min_length=1)
    product_id: str = Field(min_length=1)
    current_price: Decimal = Field(ge=0)
    original_price: Decimal | None = Field(default=None, ge=0)
    currency: str = Field(default="USD", min_length=3, max_length=3)
    availability: Availability = Availability.UNKNOWN
    stock_count: int | None = Field(default=None, ge=0)
    unit_quantity: Decimal = Field(default=Decimal("1"), gt=0)
    unit_label: str = Field(default="each", min_length=1)
    product_url: HttpUrl | None = None
    scraped_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @field_validator("currency")
    @classmethod
    def normalize_currency(cls, value: str) -> str:
        return value.upper()


class RawScrapeRecord(BaseModel):
    tenant_id: UUID = DEFAULT_TENANT_ID
    competitor: str
    source_url: str
    http_status: int | None = None
    scraped_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    payload: dict[str, Any]


class BrokenProductRecord(BaseModel):
    tenant_id: UUID = DEFAULT_TENANT_ID
    competitor: str
    source_url: str
    scraped_at: datetime
    reason: str
    raw_fields: dict[str, Any]
    selector_matches: dict[str, str | None] = Field(default_factory=dict)
