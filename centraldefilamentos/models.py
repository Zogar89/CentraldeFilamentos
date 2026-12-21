from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Literal

StockStatus = Literal["in_stock", "out_of_stock", "unknown"]
SourceRunStatus = Literal["ok", "error"]
ImageSource = Literal["manufacturer", "provider", ""]
ColorReviewStatus = Literal["", "provisional"]


@dataclass(frozen=True)
class RawStockItem:
    source_id: str
    provider_name: str
    provider_zone: str
    provider_url: str
    original_name: str
    stock_quantity: int | None
    source_url: str
    brand_hint: str = ""
    updated_at: str = ""
    provider_sku: str = ""
    provider_ean: str = ""


@dataclass(frozen=True)
class NormalizedFields:
    material: str
    variant: str
    color: str
    diameter_mm: float | None
    weight_g: int | None
    brand: str
    manufacturer_name: str
    subrange: str = ""
    finish: str = ""


@dataclass(frozen=True)
class Offer:
    source_id: str
    provider_name: str
    provider_zone: str
    provider_url: str
    original_name: str
    stock_quantity: int | None
    stock_status: StockStatus
    source_url: str
    updated_at: str
    provider_sku: str = ""
    provider_ean: str = ""

    def to_dict(self) -> dict[str, object]:
        data = asdict(self)
        for key in ("provider_sku", "provider_ean"):
            if not data[key]:
                del data[key]
        return data


@dataclass(frozen=True)
class ProductGroup:
    id: str
    material: str
    variant: str
    color: str
    diameter_mm: float | None
    weight_g: int | None
    brand: str
    manufacturer_name: str
    manufacturer_product_url: str
    image_url: str
    thumbnail_url: str
    image_source: ImageSource
    pantone: str
    pantone_hex: str
    material_finish: str
    material_swatch_url: str
    estimated_color_hex: str
    estimated_color_confidence_band: str
    estimated_color_confidence_interval: list[float]
    estimated_color_source: str
    estimated_color_warning: str
    sku: str
    ean: str
    subrange: str
    finish: str
    display_name: str
    offers: list[Offer]
    color_review_status: ColorReviewStatus = ""

    def to_dict(self) -> dict[str, object]:
        payload = asdict(self)
        payload["subrange"] = str(self.subrange)
        payload["finish"] = str(self.finish)
        payload["offers"] = [offer.to_dict() for offer in self.offers]
        if not self.color_review_status:
            payload.pop("color_review_status")
        if not self.estimated_color_hex:
            for key in tuple(payload):
                if key.startswith("estimated_color_"):
                    payload.pop(key)
        return payload


@dataclass(frozen=True)
class ProviderStats:
    total_stock_units: int
    total_stock_kg: float
    product_count: int
    in_stock_product_count: int
    out_of_stock_product_count: int
    stock_delta_units: int | None = None

    def to_dict(self) -> dict[str, object]:
        payload = asdict(self)
        if self.stock_delta_units is None:
            payload.pop("stock_delta_units")
        return payload


@dataclass(frozen=True)
class SourceStatus:
    id: str
    name: str
    zone: str
    homepage_url: str
    source_url: str
    contact_whatsapp_url: str
    contact_phone: str
    contact_email: str
    address: str
    contact_url: str
    last_success_at: str
    last_attempt_at: str
    status: SourceRunStatus
    error_message: str
    stats: ProviderStats
    stock_signature: str = ""
    stock_unchanged_since: str = ""

    def to_dict(self) -> dict[str, object]:
        payload = asdict(self)
        payload["stats"] = self.stats.to_dict()
        return payload


@dataclass(frozen=True)
class ManufacturerInfo:
    id: str
    name: str
    official_site_url: str
    products_url: str
    has_official_product_pages: bool

    def to_dict(self) -> dict[str, object]:
        return asdict(self)
