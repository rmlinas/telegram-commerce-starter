import csv
import io
import re
import time

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import ValidationError

from . import cart, catalog, checkout, merchant
from .auth import (
    TelegramAuthError,
    create_session,
    current_user,
    require_merchant,
    revoke_session,
    validate_telegram_init_data,
)
from .config import Settings
from .dependencies import get_db, get_settings
from .db import Database
from .errors import ApiError
from .payments import SimulatorPaymentProvider, verify_synthetic_signature
from .response_schemas import (
    AddressResponse,
    CartResponse,
    CategoryResponse,
    MerchantOrderResponse,
    MerchantOverviewResponse,
    MerchantVariantResponse,
    InventoryItemResponse,
    ProductDetailResponse,
    ProductSummaryResponse,
    ShippingMethodResponse,
)
from .schemas import (
    ActiveRequest,
    AddressRequest,
    CartItemRequest,
    CartUpdateRequest,
    CheckoutQuoteRequest,
    DemoAuthRequest,
    MerchantCategoryInput,
    MerchantImportRequest,
    MerchantPaymentRequest,
    MerchantProductInput,
    MerchantShippingInput,
    MerchantVariantUpdate,
    OrderRequest,
    OrderResponse,
    OrderStatusRequest,
    PaymentSimulationRequest,
    QuoteResponse,
    SyntheticWebhookEvent,
    TelegramAuthRequest,
)


router = APIRouter(prefix="/api")


def _pagination_headers(response: Response, total: int, page: int, page_size: int) -> None:
    response.headers["X-Total-Count"] = str(total)
    response.headers["X-Page"] = str(page)
    response.headers["X-Page-Size"] = str(page_size)


@router.get("/health")
def health() -> dict:
    return {"status": "ok"}


@router.get("/config")
def config(settings: Settings = Depends(get_settings)) -> dict:
    return {
        "demo_auth_enabled": settings.demo_auth_enabled,
        "payment_simulator_enabled": settings.payment_simulator_enabled,
        "manual_payments_enabled": settings.manual_payments_enabled,
        "synthetic_webhook_enabled": settings.synthetic_webhook_enabled,
        "payment_workflow_configured": settings.payment_workflow_configured,
        "telegram_configured": bool(settings.telegram_bot_token),
        "store_name": settings.store_name,
        "store_currency": settings.store_currency,
        "store_locale": settings.store_locale,
    }


@router.post("/auth/telegram")
def telegram_auth(
    payload: TelegramAuthRequest,
    db: Database = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    try:
        identity, replay_hash = validate_telegram_init_data(
            payload.init_data, settings.telegram_bot_token, settings.telegram_auth_max_age_seconds
        )
        token, user = create_session(db, settings, identity, init_data_hash=replay_hash)
    except TelegramAuthError as error:
        raise ApiError(401, str(error), code="telegram_auth_failed") from error
    return {"session_token": token, "user": user, "expires_in": settings.session_ttl_seconds}


@router.post("/auth/demo")
def demo_auth(
    payload: DemoAuthRequest,
    db: Database = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    if not settings.demo_auth_enabled:
        raise ApiError(404, "Not found", code="not_found")
    identities = {
        "alice": {"first_name": "Alice", "last_name": "Demo", "username": "demo_alice"},
        "bob": {"first_name": "Bob", "last_name": "Demo", "username": "demo_bob"},
        "merchant": {"first_name": "Morgan", "last_name": "Merchant", "username": "demo_merchant"},
    }
    token, user = create_session(db, settings, identities[payload.user], demo_key=f"demo-{payload.user}")
    return {"session_token": token, "user": user, "expires_in": settings.session_ttl_seconds}


@router.get("/auth/me")
def me(user: dict = Depends(current_user)) -> dict:
    return {"user": user}


@router.post("/auth/logout")
def logout(request: Request, db: Database = Depends(get_db)) -> dict:
    revoke_session(db, request)
    return {"ok": True}


@router.get("/categories", response_model=list[CategoryResponse])
def categories(db: Database = Depends(get_db)) -> list[dict]:
    return catalog.list_categories(db)


@router.get("/products", response_model=list[ProductSummaryResponse])
def products(
    response: Response,
    search: str = Query(default="", max_length=100),
    category: str = Query(default="", max_length=80),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
    db: Database = Depends(get_db),
) -> list[dict]:
    items, total = catalog.list_products_page(db, search, category, page, page_size)
    _pagination_headers(response, total, page, page_size)
    return items


@router.get("/products/{slug}", response_model=ProductDetailResponse)
def product(slug: str, db: Database = Depends(get_db)) -> dict:
    return catalog.get_product(db, slug)


@router.get("/cart", response_model=CartResponse)
def get_cart(user: dict = Depends(current_user), db: Database = Depends(get_db)) -> dict:
    return cart.get_cart(db, user["id"])


@router.post("/cart/items", response_model=CartResponse)
def add_cart_item(
    payload: CartItemRequest, user: dict = Depends(current_user), db: Database = Depends(get_db)
) -> dict:
    return cart.add_cart_item(db, user["id"], payload.variant_id, payload.quantity)


@router.patch("/cart/items/{item_id}", response_model=CartResponse)
def update_cart_item(
    item_id: int, payload: CartUpdateRequest, user: dict = Depends(current_user), db: Database = Depends(get_db)
) -> dict:
    return cart.update_cart_item(db, user["id"], item_id, payload.quantity)


@router.delete("/cart/items/{item_id}", response_model=CartResponse)
def delete_cart_item(
    item_id: int, user: dict = Depends(current_user), db: Database = Depends(get_db)
) -> dict:
    return cart.remove_cart_item(db, user["id"], item_id)


@router.post("/addresses", status_code=201, response_model=AddressResponse)
def add_address(
    payload: AddressRequest, user: dict = Depends(current_user), db: Database = Depends(get_db)
) -> dict:
    return cart.create_address(db, user["id"], payload.model_dump())


@router.get("/addresses", response_model=list[AddressResponse])
def addresses(user: dict = Depends(current_user), db: Database = Depends(get_db)) -> list[dict]:
    return cart.list_addresses(db, user["id"])


@router.get("/shipping-methods", response_model=list[ShippingMethodResponse])
def shipping_methods(db: Database = Depends(get_db)) -> list[dict]:
    return cart.list_shipping_methods(db)


@router.post("/checkout/quote", response_model=QuoteResponse)
def checkout_quote(
    payload: CheckoutQuoteRequest,
    user: dict = Depends(current_user),
    db: Database = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    return checkout.create_quote(db, user["id"], payload.model_dump(), settings)


@router.post("/orders", response_model=OrderResponse)
def place_order(
    payload: OrderRequest,
    user: dict = Depends(current_user),
    db: Database = Depends(get_db),
    settings: Settings = Depends(get_settings),
    idempotency_key: str = Header(..., alias="Idempotency-Key", min_length=8, max_length=200),
) -> dict:
    if not re.fullmatch(r"[A-Za-z0-9._~-]{8,200}", idempotency_key):
        raise ApiError(422, "Invalid Idempotency-Key", code="validation_error")
    return checkout.create_order(db, user["id"], payload.model_dump(), idempotency_key, settings)


@router.get("/orders", response_model=list[OrderResponse])
def orders(
    response: Response,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
    user: dict = Depends(current_user),
    db: Database = Depends(get_db),
) -> list[dict]:
    items, total = checkout.list_orders_page(db, user["id"], page, page_size)
    _pagination_headers(response, total, page, page_size)
    return items


@router.get("/orders/{order_id}", response_model=OrderResponse)
def order(order_id: int, user: dict = Depends(current_user), db: Database = Depends(get_db)) -> dict:
    return checkout.get_order(db, user["id"], order_id)


@router.post("/orders/{order_id}/cancel")
def cancel_order(order_id: int, user: dict = Depends(current_user), db: Database = Depends(get_db)) -> dict:
    return checkout.cancel_order(db, user["id"], order_id)


@router.post("/payments/simulator/confirm")
def confirm_simulated_payment(
    payload: PaymentSimulationRequest,
    user: dict = Depends(current_user),
    db: Database = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    if not settings.payment_simulator_enabled:
        raise ApiError(404, "Not found", code="not_found")
    return SimulatorPaymentProvider().confirm(db, payload.order_id, user["id"], payload.outcome)


@router.post("/webhooks/payments/synthetic")
async def synthetic_payment_webhook(
    request: Request,
    db: Database = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    if not settings.synthetic_webhook_enabled:
        raise ApiError(404, "Not found", code="not_found")
    raw_body = await request.body()
    if len(raw_body) > settings.max_request_bytes:
        raise ApiError(413, "Request body is too large", code="request_too_large")
    verify_synthetic_signature(
        raw_body,
        request.headers.get("x-synthetic-signature", ""),
        request.headers.get("x-synthetic-timestamp", ""),
        settings.synthetic_webhook_secret,
    )
    try:
        event = SyntheticWebhookEvent.model_validate_json(raw_body)
    except ValidationError as error:
        raise ApiError(422, "Invalid synthetic webhook event", code="validation_error") from error
    if abs(int(time.time()) - event.occurred_at) > 300:
        raise ApiError(401, "Webhook event is outside the replay window", code="invalid_signature")
    return checkout.record_payment(
        db, event.order_id, event.outcome, "synthetic-webhook", event.event_id, event_id=event.event_id
    )


@router.get("/merchant/overview", response_model=MerchantOverviewResponse)
def merchant_overview(user: dict = Depends(require_merchant), db: Database = Depends(get_db)) -> dict:
    return merchant.merchant_overview(db)


@router.get("/merchant/products", response_model=list[ProductDetailResponse])
def merchant_products(
    response: Response,
    search: str = Query(default="", max_length=100),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
    user: dict = Depends(require_merchant),
    db: Database = Depends(get_db),
) -> list[dict]:
    items, total = merchant.list_merchant_products(db, search, page, page_size)
    _pagination_headers(response, total, page, page_size)
    return items


@router.post("/merchant/products", status_code=201, response_model=ProductDetailResponse)
def merchant_create_product(
    payload: MerchantProductInput, user: dict = Depends(require_merchant), db: Database = Depends(get_db)
) -> dict:
    return merchant.create_merchant_product(db, payload.model_dump())


@router.get("/merchant/products/{product_id}", response_model=ProductDetailResponse)
def merchant_product(product_id: int, user: dict = Depends(require_merchant), db: Database = Depends(get_db)) -> dict:
    return merchant.get_merchant_product(db, product_id)


@router.put("/merchant/products/{product_id}", response_model=ProductDetailResponse)
def merchant_update_product(
    product_id: int,
    payload: MerchantProductInput,
    user: dict = Depends(require_merchant),
    db: Database = Depends(get_db),
) -> dict:
    return merchant.update_merchant_product(db, product_id, payload.model_dump())


@router.patch("/merchant/products/{product_id}/status", response_model=ProductDetailResponse)
def merchant_product_status(
    product_id: int,
    payload: ActiveRequest,
    user: dict = Depends(require_merchant),
    db: Database = Depends(get_db),
) -> dict:
    return merchant.set_product_active(db, product_id, payload.active)


@router.patch("/merchant/variants/{variant_id}", response_model=MerchantVariantResponse)
def merchant_variant_update(
    variant_id: int,
    payload: MerchantVariantUpdate,
    user: dict = Depends(require_merchant),
    db: Database = Depends(get_db),
) -> dict:
    return merchant.update_variant(db, variant_id, payload.model_dump(), user["id"])


@router.post("/merchant/categories", status_code=201)
def merchant_create_category(
    payload: MerchantCategoryInput, user: dict = Depends(require_merchant), db: Database = Depends(get_db)
) -> dict:
    return merchant.create_category(db, payload.model_dump())


@router.patch("/merchant/categories/{category_id}")
def merchant_update_category(
    category_id: int,
    payload: MerchantCategoryInput,
    user: dict = Depends(require_merchant),
    db: Database = Depends(get_db),
) -> dict:
    return merchant.update_category(db, category_id, payload.model_dump())


@router.get("/merchant/shipping-methods", response_model=list[ShippingMethodResponse])
def merchant_shipping(user: dict = Depends(require_merchant), db: Database = Depends(get_db)) -> list[dict]:
    return merchant.list_merchant_shipping(db)


@router.post("/merchant/shipping-methods", status_code=201, response_model=ShippingMethodResponse)
def merchant_create_shipping(
    payload: MerchantShippingInput, user: dict = Depends(require_merchant), db: Database = Depends(get_db)
) -> dict:
    return merchant.create_shipping_method(db, payload.model_dump())


@router.patch("/merchant/shipping-methods/{method_id}", response_model=ShippingMethodResponse)
def merchant_update_shipping(
    method_id: int,
    payload: MerchantShippingInput,
    user: dict = Depends(require_merchant),
    db: Database = Depends(get_db),
) -> dict:
    return merchant.update_shipping_method(db, method_id, payload.model_dump())


@router.post("/merchant/import/preview")
def merchant_import_preview(
    payload: MerchantImportRequest, user: dict = Depends(require_merchant), db: Database = Depends(get_db)
) -> dict:
    return merchant.import_products(db, payload.model_dump(), apply=False)


@router.post("/merchant/import/apply")
def merchant_import_apply(
    payload: MerchantImportRequest, user: dict = Depends(require_merchant), db: Database = Depends(get_db)
) -> dict:
    return merchant.import_products(db, payload.model_dump(), apply=True)


@router.get("/merchant/export")
def merchant_export(user: dict = Depends(require_merchant), db: Database = Depends(get_db)) -> list[dict]:
    return merchant.export_products(db)


@router.get("/merchant/export.csv")
def merchant_export_csv(user: dict = Depends(require_merchant), db: Database = Depends(get_db)) -> StreamingResponse:
    rows = merchant.export_rows(db)
    output = io.StringIO()
    if rows:
        writer = csv.DictWriter(output, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    return StreamingResponse(iter([output.getvalue()]), media_type="text/csv")


@router.get("/merchant/orders", response_model=list[MerchantOrderResponse])
def merchant_orders(
    response: Response,
    search: str = Query(default="", max_length=100),
    status: str = Query(default="", max_length=40),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
    user: dict = Depends(require_merchant),
    db: Database = Depends(get_db),
) -> list[dict]:
    items, total = merchant.merchant_orders_page(db, search, status, page, page_size)
    _pagination_headers(response, total, page, page_size)
    return items


@router.get("/merchant/orders/{order_id}", response_model=MerchantOrderResponse)
def merchant_order(order_id: int, user: dict = Depends(require_merchant), db: Database = Depends(get_db)) -> dict:
    return merchant.merchant_order_detail(db, order_id)


@router.post("/merchant/orders/{order_id}/status")
def merchant_order_status(
    order_id: int,
    payload: OrderStatusRequest,
    user: dict = Depends(require_merchant),
    db: Database = Depends(get_db),
) -> dict:
    return merchant.merchant_order_status(db, order_id, payload.status, payload.reason, user["id"])


@router.post("/merchant/orders/{order_id}/payment")
def merchant_order_payment(
    order_id: int,
    payload: MerchantPaymentRequest,
    user: dict = Depends(require_merchant),
    db: Database = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    if not settings.manual_payments_enabled:
        raise ApiError(404, "Not found", code="not_found")
    return merchant.merchant_payment(db, order_id, payload.outcome, user["id"])


@router.get("/merchant/inventory", response_model=list[InventoryItemResponse])
def merchant_inventory(
    threshold: int = Query(default=3, ge=0, le=1000),
    user: dict = Depends(require_merchant),
    db: Database = Depends(get_db),
) -> list[dict]:
    return merchant.inventory_summary(db, threshold)
