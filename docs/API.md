# API contract

All endpoints are rooted at `/api`. Interactive OpenAPI UI is available at `/docs`; the generated schema is `docs/openapi.json`.

Money is stored as integer cents with an explicit currency on every quote and order. Catalog and cart prices use the configured store currency; historical quotes and orders retain their saved currency after a store-currency restart. Clients never supply authoritative prices, totals, user IDs, or order ownership. Catalog, buyer-order, merchant-product, and merchant-order list endpoints accept `page` and `page_size` (maximum 100) and return `X-Total-Count`, `X-Page`, and `X-Page-Size` headers.

Errors use `{ "detail": "...", "code": "..." }`. Validation errors do not echo request input. Common codes include `validation_error`, `telegram_auth_failed`, `quote_conflict`, `idempotency_conflict`, `adjustment_conflict`, `stock_conflict`, `duplicate_resource`, `duplicate_variant_options`, `reservation_identity_locked`, `payment_not_configured`, `order_closed`, `order_expired`, `delivery_review_required`, `invalid_transition`, and `rate_limited`.

## Authentication and configuration

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/api/health` | Liveness probe |
| GET | `/api/config` | Public demo/payment flags and store branding |
| POST | `/api/auth/telegram` | Body `{ "init_data": "..." }`; validates Telegram data and creates a session |
| POST | `/api/auth/demo` | Development-only synthetic buyer/merchant login |
| GET | `/api/auth/me` | Current user and staff flag |
| POST | `/api/auth/logout` | Revoke the current session |

Telegram validation checks the HMAC signature, ASCII hex hash format, duplicate fields, bounded JSON user fields, `auth_date`, expiration, and replay. Replay detection hashes the canonical sorted data-check string rather than the raw URL encoding, so reordering fields cannot bypass it. A successful login returns an opaque `session_token`, public user, and `expires_in`. Send it as `Authorization: Bearer <token>`; only its SHA-256 digest is stored.

Demo login requires both development mode and `ALLOW_DEMO_AUTH=true`. Production rejects demo identities and demo sessions even if an old token is presented. Merchant authorization is recomputed from the current Telegram identity and `MERCHANT_TELEGRAM_IDS` on every request; allowlist removal immediately changes an existing session's `is_staff` to false and merchant routes return 403 without revoking buyer access. Production manual payment mode requires a non-empty merchant allowlist.

## Catalog, cart, and shipping

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/api/categories` | List categories |
| GET | `/api/products?search=&category=&page=&page_size=` | Paginated catalog |
| GET | `/api/products/{slug}` | Product options, variants, images, prices, and stock |
| GET | `/api/cart` | Current user's cart |
| POST | `/api/cart/items` | `{ "variant_id": 1, "quantity": 1 }` |
| PATCH | `/api/cart/items/{item_id}` | `{ "quantity": 2 }`; zero removes the item |
| DELETE | `/api/cart/items/{item_id}` | Remove an owned cart item |
| POST | `/api/addresses` | Save a delivery address |
| GET | `/api/addresses` | Current user's addresses |
| GET | `/api/shipping-methods` | Active shipping options |

Address fields are `full_name`, `street`, `city`, `postal_code`, `country`, and optional `phone`. Unknown fields and whitespace-only required values are rejected.

## Quote and order

Create a quote:

```http
POST /api/checkout/quote
Authorization: Bearer <buyer-token>
Content-Type: application/json

{
  "address": {
    "full_name": "Example Customer",
    "street": "1 Example Street",
    "city": "Example City",
    "postal_code": "10001",
    "country": "US",
    "phone": ""
  },
  "shipping_method_id": 1
}
```

The response contains `quote_id`, `version`, immutable `items`, `address`, shipping, amounts, `currency`, `can_order`, and expiry timestamps. Every item snapshots product ID/slug/name, variant ID/SKU/name, selected option IDs/names/value IDs/labels, quantity, price, stock, and availability.

Confirm that exact quote:

```http
POST /api/orders
Authorization: Bearer <buyer-token>
Idempotency-Key: example-checkout-0001
Content-Type: application/json

{
  "quote_id": "quote-from-response",
  "seen_total_cents": 1699,
  "seen_version": 1
}
```

The idempotency key is bound to the quote ID, version, seen total, and configured payment mode. A legitimate retry returns the original order. Reusing the key with a different binding returns `409 idempotency_conflict`.

If cart contents, product/variant identity, selected options, prices, stock, currency, or shipping change, the server returns `409 quote_conflict` with a refreshed `quote`. The client must display that quote and explicitly confirm it; it must not retry the old total or assume that a same-price SKU/option edit is harmless.

Order responses include immutable `delivery` and `address_id`, `shipping_method_id`, `shipping_method_name`, complete product/SKU/option item snapshots, amounts, currency, quote binding, expiry, reservation release timestamp, `stock_state`, cancellation reason, payment, and status history. Legacy orders without a recoverable address have `delivery_review_required=true`; their blank snapshot is not treated as fulfillable, and fulfilment transitions return `409 delivery_review_required` until an operator repairs and reviews the record.

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/api/orders` | Current user's paginated order history |
| GET | `/api/orders/{order_id}` | Owned order details; other users receive 404 |
| POST | `/api/orders/{order_id}/cancel` | Cancel a pending order and release stock once; paid/fulfilled orders require a refund workflow |
| POST | `/api/payments/simulator/confirm` | Development simulator confirmation |
| POST | `/api/webhooks/payments/synthetic` | Development signed synthetic webhook |

Order states are `pending_payment`, `paid`, `fulfilled`, `dispatched`, `completed`, `cancelled`, and `expired`. Pending orders reserve available stock. Expiry, pending-order cancellation, and payment failure release it exactly once; payment success consumes it. Paid and fulfilled orders cannot be cancelled without a separate refund/cancellation adapter. Payment, cancellation, and expiry check `expires_at <= now` inside the same `BEGIN IMMEDIATE` transaction as the transition. At the exact boundary and afterwards, payment returns `409 order_expired`; the expiry and stock release are committed before that error is returned. Late payment events cannot reopen closed orders.

The synthetic webhook requires `X-Synthetic-Timestamp` and `X-Synthetic-Signature` headers. The signature is lowercase hex HMAC-SHA-256 of the raw body using the configured development secret. The JSON event contains `event_id`, `order_id`, `outcome`, and `occurred_at`. Timestamps and event IDs are replay-protected.

## Merchant API

Every `/api/merchant/*` route requires a currently authorized staff session. Buyer sessions and revoked staff sessions receive 403. There is no default admin account.

Key routes:

- `GET /api/merchant/overview`
- `GET|POST /api/merchant/products`
- `GET|PUT /api/merchant/products/{product_id}`
- `PATCH /api/merchant/products/{product_id}/status`
- `PATCH /api/merchant/variants/{variant_id}`
- `POST|PATCH /api/merchant/categories` and `/api/merchant/shipping-methods`
- `POST /api/merchant/import/preview` and `/api/merchant/import/apply`
- `GET /api/merchant/export` and `/api/merchant/export.csv`
- `GET /api/merchant/orders?search=&status=&page=&page_size=` (search by order ID, customer, or SKU), `/api/merchant/orders/{order_id}`
- `POST /api/merchant/orders/{order_id}/status`
- `POST /api/merchant/orders/{order_id}/payment` in manual mode
- `GET /api/merchant/inventory`

`GET /api/merchant/overview` returns `revenue_by_currency` as ordered `{ "currency", "total_cents" }` rows for paid, fulfilled, dispatched, and completed orders. Amounts in different currencies are never summed together.

`PATCH /api/merchant/variants/{variant_id}` accepts price-only changes, or a stock operation with `expected_stock_version` and a unique `adjustment_id`. Absolute `stock` sets the available count; `stock_delta` transactionally changes that available count. Both reject stale versions with `409 stock_conflict`. Replaying the same adjustment ID and payload returns the current variant without applying the delta twice; reusing the ID for a different payload returns `409 adjustment_conflict`. Responses include `stock`, `reserved_stock`, `physical_stock`, and `stock_version`, and inventory events record the actor and before/after accounting fields. Full product PUT identity/option edits are locked with `409 reservation_identity_locked` while any variant has a pending reservation.

See [MERCHANT.md](MERCHANT.md) for product/import examples and [SECURITY.md](SECURITY.md) for authorization and deployment controls.
