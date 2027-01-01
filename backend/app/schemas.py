from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


SQLITE_MAX_INT = 9_223_372_036_854_775_807
PositiveId = Annotated[int, Field(gt=0, le=SQLITE_MAX_INT)]
MoneyCents = Annotated[int, Field(ge=0, le=100_000_000_000)]
TotalCents = Annotated[int, Field(ge=0, le=1_000_000_000_000_000)]
StockQuantity = Annotated[int, Field(ge=0, le=1_000_000)]


class RequestModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, strict=True)


class TelegramAuthRequest(RequestModel):
    init_data: str = Field(min_length=1, max_length=16384)


class DemoAuthRequest(RequestModel):
    user: Literal["alice", "bob", "merchant"] = "alice"


class CartItemRequest(RequestModel):
    variant_id: PositiveId
    quantity: int = Field(ge=1, le=20)


class CartUpdateRequest(RequestModel):
    quantity: int = Field(ge=0, le=20)


class AddressRequest(RequestModel):
    full_name: str = Field(min_length=1, max_length=120)
    street: str = Field(min_length=1, max_length=200)
    city: str = Field(min_length=1, max_length=120)
    postal_code: str = Field(min_length=1, max_length=30)
    country: str = Field(min_length=2, max_length=80)
    phone: str | None = Field(default=None, max_length=40)


class CheckoutQuoteRequest(RequestModel):
    address: AddressRequest
    shipping_method_id: PositiveId


class OrderRequest(RequestModel):
    quote_id: str = Field(min_length=8, max_length=128)
    seen_total_cents: TotalCents
    seen_version: Annotated[int, Field(ge=1, le=1_000_000)]


class PaymentSimulationRequest(RequestModel):
    order_id: PositiveId
    outcome: Literal["succeeded", "failed"] = "succeeded"


class MerchantPaymentRequest(RequestModel):
    outcome: Literal["succeeded", "failed"]


class OrderStatusRequest(RequestModel):
    status: Literal["fulfilled", "dispatched", "completed", "cancelled"]
    reason: str | None = Field(default=None, max_length=200)


class ActiveRequest(RequestModel):
    active: bool


class MerchantCategoryInput(RequestModel):
    slug: str = Field(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$", max_length=80)
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(min_length=1, max_length=500)


class MerchantShippingInput(RequestModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(min_length=1, max_length=500)
    price_cents: MoneyCents
    active: bool = True


class MerchantOptionValueInput(RequestModel):
    id: PositiveId | None = None
    label: str = Field(min_length=1, max_length=80)


class MerchantOptionInput(RequestModel):
    id: PositiveId | None = None
    name: str = Field(min_length=1, max_length=80)
    values: list[MerchantOptionValueInput] = Field(min_length=1, max_length=20)


class MerchantVariantInput(RequestModel):
    id: PositiveId | None = None
    sku: str = Field(min_length=1, max_length=100)
    name: str = Field(min_length=1, max_length=160)
    price_cents: MoneyCents
    stock: StockQuantity
    option_value_ids: list[PositiveId] = Field(default_factory=list, max_length=20)
    option_selections: dict[str, str] = Field(default_factory=dict)


class MerchantProductInput(RequestModel):
    category_id: PositiveId
    slug: str = Field(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$", max_length=80)
    name: str = Field(min_length=1, max_length=160)
    description: str = Field(min_length=1, max_length=2000)
    image_urls: list[str] = Field(default_factory=list, max_length=10)
    active: bool = True
    options: list[MerchantOptionInput] = Field(default_factory=list, max_length=10)
    variants: list[MerchantVariantInput] = Field(min_length=1, max_length=100)


class MerchantImportRequest(RequestModel):
    products: list[MerchantProductInput] = Field(min_length=1, max_length=500)


class MerchantVariantUpdate(RequestModel):
    price_cents: MoneyCents | None = None
    stock: StockQuantity | None = None
    stock_delta: int | None = Field(default=None, ge=-100000, le=100000)
    expected_stock_version: Annotated[int, Field(ge=1, le=1_000_000)] | None = None
    adjustment_id: str | None = Field(
        default=None,
        min_length=8,
        max_length=200,
        pattern=r"^[A-Za-z0-9._~-]+$",
    )

    @model_validator(mode="after")
    def one_stock_operation(self):
        if self.stock is not None and self.stock_delta is not None:
            raise ValueError("Use stock or stock_delta, not both")
        if self.price_cents is None and self.stock is None and self.stock_delta is None:
            raise ValueError("At least one update is required")
        stock_operation = self.stock is not None or self.stock_delta is not None
        if self.stock_delta == 0:
            raise ValueError("stock_delta must be non-zero")
        if stock_operation and (self.expected_stock_version is None or self.adjustment_id is None):
            raise ValueError("Stock changes require expected_stock_version and adjustment_id")
        if not stock_operation and (self.expected_stock_version is not None or self.adjustment_id is not None):
            raise ValueError("Stock version and adjustment ID require a stock operation")
        return self


class SyntheticWebhookEvent(RequestModel):
    event_id: str = Field(min_length=8, max_length=128)
    order_id: PositiveId
    outcome: Literal["succeeded", "failed"]
    occurred_at: PositiveId


class AddressSnapshotResponse(BaseModel):
    full_name: str
    street: str
    city: str
    postal_code: str
    country: str
    phone: str | None = None


class QuoteOptionResponse(BaseModel):
    option_id: int
    option_name: str
    value_id: int
    value_label: str


class QuoteItemResponse(BaseModel):
    variant_id: int
    product_id: int
    product_slug: str
    product_name: str
    variant_name: str
    sku: str
    options: list[QuoteOptionResponse]
    quantity: int
    unit_price_cents: int
    line_total_cents: int
    stock: int
    active: bool


class QuoteResponse(BaseModel):
    quote_id: str
    version: int
    status: str
    items: list[QuoteItemResponse]
    address: AddressSnapshotResponse
    shipping_method_id: int
    shipping_method_name: str
    subtotal_cents: int
    shipping_cents: int
    total_cents: int
    currency: str
    can_order: bool
    created_at: int
    expires_at: int


class OrderItemResponse(BaseModel):
    id: int
    variant_id: int
    product_id: int | None
    sku: str
    product_slug: str
    options: list[QuoteOptionResponse]
    product_name: str
    variant_name: str
    quantity: int
    unit_price_cents: int
    line_total_cents: int


class PaymentResponse(BaseModel):
    provider: str
    status: str
    external_id: str
    event_id: str | None


class OrderStatusHistoryResponse(BaseModel):
    from_status: str | None
    to_status: str
    reason: str | None
    actor_user_id: int | None
    created_at: str


class OrderResponse(BaseModel):
    id: int
    status: str
    quote_id: str | None
    quote_version: int | None
    delivery: AddressSnapshotResponse
    delivery_review_required: bool
    address_id: int | None
    shipping_method_id: int | None
    shipping_method_name: str
    subtotal_cents: int
    shipping_cents: int
    total_cents: int
    currency: str
    created_at: str
    expires_at: int | None
    reservation_released_at: int | None
    stock_state: str
    cancel_reason: str | None
    items: list[OrderItemResponse]
    payment: PaymentResponse | None
    status_history: list[OrderStatusHistoryResponse]
