# Security threat model and deployment controls

## Trust boundaries

- Telegram `initDataUnsafe` and browser forms are untrusted input.
- The backend is the only authority for user identity, prices, stock, quotes, order ownership, staff roles, and payment state.
- The browser may display a quote or total, but the server must approve the exact quote before reserving stock.
- Merchant and buyer sessions are distinct. Every merchant route requires `require_merchant`; buyer routes use the current user ID from the session, never a path/body user ID. Staff status is recomputed from the current allowlist on every request rather than trusted from a persisted login-time flag.

## Authentication and sessions

The backend validates the classic Telegram bot-token HMAC construction, sorted fields, ASCII hex hash, age, duplicate fields, bounded identity fields, and replay. Replay detection uses the canonical sorted data-check string, so changing the raw field order cannot create a new replay identity. Invalid Unicode/hash input receives a controlled 401 rather than a server error. A successful login creates a random opaque token; only its SHA-256 digest is stored. Sessions expire and can be revoked at logout.

The frontend tries an existing session before exchanging initData again, avoiding unnecessary replay. Each API request captures its bearer token. A 401 clears the session and checkout draft only if that token is still current. The auth store also checks that the operation is still the latest one and that its starting token still matches before applying a response. This covers configuration, session restoration, Telegram and demo login, logout, and their error paths. A delayed logout cannot clear a newer buyer’s draft, even if both logout requests started with the same token.

Demo identities and demo tokens are rejected in production. Production startup also refuses a database containing demo users or reserved synthetic products. Removing a Telegram ID from `MERCHANT_TELEGRAM_IDS` immediately removes merchant privileges from existing sessions; the identity can retain only buyer access. Production manual payment mode fails startup without a configured merchant.

## Checkout and payment integrity

Quotes are server-issued and immutable. Order creation binds the quote ID, version, seen total, and payment mode to an idempotency key. Product/variant identity, selected options, price, stock, cart, currency, or shipping changes produce `quote_conflict` and a refreshed quote; silent repricing or same-price identity substitution is not allowed. Full product identity edits are locked while a reservation is pending.

SQLite `BEGIN IMMEDIATE` and conditional stock updates protect last-stock purchases. Multi-line failures roll back all writes. Stock mutations increment an optimistic version; merchant set/delta operations require that version and an idempotent adjustment ID, with actor/request audit and replay protection. Pending reservations expire and release stock exactly once. Payment success consumes the reservation; failure/pending-cancellation/expiry releases it. Payment, cancellation, and expiry recheck the deadline in the same write transaction, and late errors do not roll back committed expiry. Paid and fulfilled orders cannot be cancelled without a refund adapter. Late webhook events cannot revive closed orders, and a reused event ID with a changed outcome is rejected.

The synthetic webhook uses raw-body HMAC, a five-minute timestamp window, and unique event IDs. It is for development only. A real provider requires signed webhooks, secret rotation, idempotent event processing, and production replay monitoring.

## Input and resource controls

Request models forbid unknown fields, use strict types, trim strings, enforce required fields and numeric bounds, and limit collection sizes. Request bodies have a configurable size limit enforced from both `Content-Length` and the actual received body. Authentication, order, and merchant writes have a per-process rate limit. Catalog/order lists are paginated. Validation errors omit input values.

The rate limiter is intentionally in-memory and per process. Use a shared edge/database rate limiter for multi-instance production deployments. Schema migration refuses unsupported future versions, and legacy orders with missing delivery snapshots remain fulfilment-blocked pending manual repair. Checkout address drafts are erased on logout, session expiry, and account switch; pending recovery records contain only order ID and idempotency key.

## Environment and data isolation

Development defaults to `data/demo.sqlite3`; production defaults to `data/production.sqlite3`. Demo seed data is development-only. Production requires a bot token, refuses demo seed configuration and payment modes other than `none` or `manual`, requires a merchant allowlist for `manual`, and rejects demo records at startup.

Use explicit `scripts/reset_db.py --yes` only for development. Backup and restore helpers use SQLite's online backup API and are tested on synthetic databases. Real backups should be encrypted and access-controlled.

## Browser and deployment headers

API/static responses, including early rate/size-limit errors, include `X-Content-Type-Options`, `Referrer-Policy`, `Permissions-Policy`, and a CSP with Telegram `frame-ancestors`. The CSP allows the official Telegram script host and same-origin application assets without inline script permission. Telegram's script is not bundled or redistributed.

Deploy behind HTTPS with a restrictive reverse proxy, secret management, request/body limits at the edge, backups, monitoring, and log review. Do not log initData, session tokens, webhook secrets, addresses, or order PII.

## Remaining production responsibilities

SQLite single-writer scaling, distributed rate limiting, real payment provider integration, production webhook monitoring, tax/shipping integrations, and high-availability deployment require separate review. The starter does not claim complex international tax compliance or production scale certification.
