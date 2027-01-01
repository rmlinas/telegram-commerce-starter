from pydantic import BaseModel

from .schemas import OrderResponse


class CategoryResponse(BaseModel):
    id: int
    slug: str
    name: str
    description: str
    product_count: int


class ProductSummaryResponse(BaseModel):
    id: int
    slug: str
    name: str
    description: str
    image_emoji: str
    image_urls: list[str]
    accent: str
    category_slug: str
    category_name: str
    min_price_cents: int
    max_price_cents: int
    available_variants: int


class OptionValueResponse(BaseModel):
    id: int
    label: str


class ProductOptionResponse(BaseModel):
    id: int
    name: str
    values: list[OptionValueResponse]


class VariantResponse(BaseModel):
    id: int
    sku: str
    name: str
    price_cents: int
    stock: int
    stock_version: int
    reserved_stock: int | None = None
    physical_stock: int | None = None
    option_value_ids: list[int]
    active: bool | None = None


class MerchantVariantResponse(VariantResponse):
    product_id: int
    reserved_stock: int
    physical_stock: int


class ProductDetailResponse(BaseModel):
    id: int
    category_id: int | None = None
    slug: str
    name: str
    description: str
    image_emoji: str
    image_urls: list[str]
    accent: str
    active: bool | None = None
    category_slug: str
    category_name: str
    options: list[ProductOptionResponse]
    variants: list[VariantResponse]


class CartItemResponse(BaseModel):
    id: int
    variant_id: int
    quantity: int
    product_name: str
    product_slug: str
    variant_name: str
    sku: str
    image_emoji: str
    unit_price_cents: int
    line_total_cents: int
    stock: int


class CartResponse(BaseModel):
    items: list[CartItemResponse]
    subtotal_cents: int
    total_items: int


class AddressResponse(BaseModel):
    id: int
    full_name: str
    street: str
    city: str
    postal_code: str
    country: str
    phone: str | None
    created_at: str


class ShippingMethodResponse(BaseModel):
    id: int
    name: str
    description: str
    price_cents: int
    active: bool | None = None


class RevenueByCurrencyResponse(BaseModel):
    currency: str
    total_cents: int


class MerchantOverviewResponse(BaseModel):
    active_products: int
    low_stock_variants: int
    pending_orders: int
    revenue_by_currency: list[RevenueByCurrencyResponse]


class MerchantOrderResponse(OrderResponse):
    buyer: dict | None = None


class InventoryItemResponse(BaseModel):
    variant_id: int
    sku: str
    variant_name: str
    stock: int
    product_name: str
