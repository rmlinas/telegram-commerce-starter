# Telegram Commerce Starter

A self-contained, MIT-licensed Telegram Mini App commerce starter with a Vue 3 frontend, FastAPI backend, and SQLite persistence. It includes a synthetic catalog, original vector product artwork, buyer checkout, and a separately authorized merchant workspace.

This is a working application skeleton for a small business, not just a happy-path demo. A developer can replace the synthetic catalog and payment adapter and adapt the UI to a real shop.

## Buyer and merchant capabilities

- Mobile-first Vue 3, TypeScript, Pinia, and Vue Router UI with Telegram light/dark themes, BackButton, safe areas, keyboard/focus states, and browser fallback.
- Original synthetic SVG product cards and galleries, search, category filters, variant availability, stock indicators, cart, and order history.
- Server-issued checkout quotes with immutable product/variant identity, selected options, prices, currency, shipping, delivery address, quote version, and seen total.
- Explicit quote review and reconfirmation when item identity, options, price, stock, cart, currency, or shipping changes. No silent repricing.
- Durable idempotency binding, delivery/shipping/SKU snapshots, reservation expiry, cancellation, payment transitions, and status history.
- Simulator, explicit offline manual confirmation, and signed synthetic webhook payment adapters. No real charges or credentials.
- Staff-only merchant API and UI for product/category/variant management, SKU prices, optimistic and idempotent stock adjustments, deactivation, shipping, JSON import preview/apply, JSON/CSV export, inventory summaries, and order fulfilment.
- Paginated buyer catalog/order history and merchant product/order lists with total counts and previous/next controls.
- Strict request/response models, pagination, schema migrations, backup/restore helpers, security headers, rate/size limits, and demo/production isolation.

## Quick start: one command

Requirements: Python 3.12+, Node.js 22+, npm, and [uv](https://docs.astral.sh/uv/). The development script binds only to loopback interfaces.

```bash
./scripts/dev.sh
```

The script installs locked dependencies, starts FastAPI on `127.0.0.1:8000`, and starts Vite on `127.0.0.1:5173`. Open **http://127.0.0.1:5173**.

Use **Enter local demo** for a buyer or **Enter merchant demo** for the staff workspace. Both are synthetic development identities. Demo login requires both `APP_ENV=development` and `ALLOW_DEMO_AUTH=true`; it is always disabled in production.

Useful commands:

```bash
make test-api       # API, security, lifecycle, merchant, and migration tests
make test-browser   # real Chromium buyer/merchant and synthetic Telegram bridge tests
make lint           # Ruff + vue-tsc
make build          # production frontend build
make screenshots    # regenerate real demo screenshots
make openapi        # regenerate docs/openapi.json
make benchmark      # synthetic SQLite and bundle measurements
```

For browser tests, install Chromium once with `npx playwright install chromium`. On a new Linux CI runner, use `npx playwright install --with-deps chromium`.

## Demo screens

These images were captured from the running application at a 390 px mobile viewport.

### Catalog

![Synthetic mobile catalog](docs/screenshots/catalog.png)

### Product gallery and variants

![Product gallery and variants](docs/screenshots/product.png)

### Quote review

![Quote review](docs/screenshots/quote.png)

### Merchant workspace

![Merchant workspace](docs/screenshots/merchant.png)

## Architecture

```text
Telegram WebApp / browser
        |
        |  raw initData login, then opaque Bearer session
        v
Vue 3 + Pinia + Vue Router (src/)
        |
        |  same-origin /api requests (Vite proxy in development)
        v
FastAPI domain modules (backend/app/)
  catalog | cart | checkout | payments | merchant | auth
        |
        v
SQLite schema v3 (quotes, orders, snapshots, versioned inventory, history)
```

`checkout.py` owns quote/order invariants and stock transitions. `payments.py` contains the provider protocol and synthetic adapters. `merchant.py` contains staff catalog, inventory, import/export, and fulfilment operations. `catalog.py` and `cart.py` own buyer read/cart operations. `service.py` is only a compatibility facade.

Money is stored as integer cents with an explicit currency on every quote and order. Catalog and cart prices use the configured display currency and locale returned by `/api/config`; historical quotes and orders always retain their saved currency, and merchant revenue is grouped by currency rather than added across currencies. No complex international tax calculation is claimed.

## Checkout and order lifecycle

1. The buyer submits a delivery address and shipping method to `POST /api/checkout/quote`.
2. The server stores an immutable quote containing cart lines, product ID/slug/name, variant ID/SKU/name, selected option IDs/labels, quantities, current prices, stock, address, shipping, currency, version, and expiry.
3. The buyer reviews the quote. `POST /api/orders` requires the quote ID, version, seen total, and an `Idempotency-Key` header.
4. If any cart line, product/variant identity, selected option, price, stock, currency, or shipping detail changed, the server returns `409 quote_conflict` with a refreshed quote. The buyer must explicitly review and confirm it.
5. Order creation locks SQLite with `BEGIN IMMEDIATE`, revalidates the complete quote, conditionally reserves stock and increments its version, writes immutable delivery/item snapshots, and clears the cart. A retry with the same idempotency binding returns the original order; a changed binding conflicts.
6. A pending order reserves stock until payment, cancellation, or expiry. Expiry and failure release stock exactly once. Payment success consumes the reservation. Payment, cancellation, and expiry recheck the deadline inside the same write transaction; late events cannot revive expired or cancelled orders, and a late-error response does not roll back a committed expiry.
7. Merchant status transitions are `pending_payment → paid → fulfilled → dispatched → completed`. Pending orders can be cancelled; paid or fulfilled orders cannot be cancelled in this starter because no refund adapter is implemented. Every transition is recorded in order history.

Pending orders can be recovered from order history after refresh, timeout, lost response, or restart. The checkout draft is kept in user-scoped `sessionStorage`; the server quote/order/idempotency records are durable in SQLite. Resolved drafts are cleared, **Start new checkout** supports consecutive purchases, and pending recovery records retain only order ID/idempotency key rather than address PII. Logout, session expiry, and account switch erase checkout storage.

## Payment modes

| `PAYMENT_MODE` | Availability | Behavior |
| --- | --- | --- |
| `none` | default | Order creation fails before stock changes |
| `simulator` | development only | Local direct test confirmation; no network charge |
| `manual` | explicit configuration | Buyer order stays pending until authorized merchant confirmation |
| `synthetic_webhook` | development only | HMAC-signed, timestamp-bounded, replay-safe test webhook |

The simulator and synthetic webhook are never enabled in production; production configuration accepts only `none` or `manual` and fails fast otherwise. Production `manual` additionally requires at least one configured `MERCHANT_TELEGRAM_IDS` identity so orders cannot enter a workflow with no authorized merchant. Manual mode is an offline workflow, not a real payment integration. A production adapter must implement `PaymentProvider` with real signed webhooks, idempotent fulfillment, secret management, and replay protection.

For synthetic webhook tests, set a development-only `SYNTHETIC_WEBHOOK_SECRET`. The endpoint is `/api/webhooks/payments/synthetic`; signatures cover the raw body, timestamp, and unique event ID. Never use real credentials in tests or source control.

## Connect a Telegram bot

1. Create a bot with **@BotFather** and keep its token secret.
2. Deploy the frontend and API to your own HTTPS host. The production server can serve `dist/` when `FRONTEND_DIST=dist` is set.
3. In BotFather, open **Bot Settings → Configure Mini App** and set the deployed HTTPS Mini App URL. See the official [Telegram Mini Apps documentation](https://core.telegram.org/bots/webapps).
4. Configure production environment variables, including a separate production database and `SEED_DEMO_DATA=false`.
5. Open the Mini App from Telegram. The frontend sends raw `initData` to `/api/auth/telegram`; the server validates it and creates an opaque session.

The backend implements the classic bot-token HMAC construction from the official documentation, including sorted fields, expiration, malformed hash handling, and replay rejection. The optional Ed25519 third-party validation flow is not required when this backend owns the bot token.

For staff Telegram users, set `MERCHANT_TELEGRAM_IDS` to a comma-separated allowlist of Telegram user IDs. There are no default admin credentials and no public admin registration. The development-only merchant demo identity is unavailable in production. Staff authorization is rechecked against the current allowlist on every authenticated request, so removing an employee immediately revokes merchant access for existing sessions without terminating their buyer session.

Example production process (manual offline payment mode):

```bash
npm ci
npm run build
uv sync --frozen --no-dev
APP_ENV=production \
TELEGRAM_BOT_TOKEN='your-bot-token' \
DATABASE_PATH='/persistent/path/production.sqlite3' \
SEED_DEMO_DATA=false \
PAYMENT_MODE=manual \
FRONTEND_DIST='dist' \
uv run uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

Put a HTTPS reverse proxy in front of the loopback server. Use persistent storage, restricted secret access, backups, monitoring, and rate limiting at the deployment layer. If no usable payment mode is selected, order creation is blocked before stock changes.

## Merchant workflow

Open **Merchant** in the navigation after staff login. The workspace provides:

- sales, pending order, low-stock, and recorded revenue summaries grouped by each order's saved currency;
- product creation with category, SKU, price, stock, description, and local asset path;
- full product editing for options, values, variants, SKUs, prices, and activation state; duplicate option combinations and ambiguous selections are rejected, and full product identity edits are locked while a reservation is pending;
- category and shipping-method creation/editing, plus variant stock adjustments with optimistic versions, idempotency IDs, actor audit, and inventory events;
- explicit available/reserved/physical stock counts; `stock` means available units, while physical units equal available plus currently reserved units;
- JSON import preview and atomic apply, with the original JSON preserved after preview;
- JSON and flat CSV catalog export;
- paginated product and order lists, order search by ID, customer, or SKU and status filtering, delivery snapshots, manual payment confirmation, fulfilment, dispatch, completion, and pending-order cancellation.

The JSON import format uses the same product shape as the merchant API. New options can be selected by name and label through `option_selections`; existing edits can use `option_value_ids`.

```json
{
  "products": [
    {
      "category_id": 1,
      "slug": "example-notebook",
      "name": "Example Notebook",
      "description": "Synthetic import example",
      "image_urls": ["/assets/products/cloud-notebook.svg"],
      "active": true,
      "options": [{"name": "Color", "values": [{"label": "Ink"}]}],
      "variants": [
        {
          "sku": "EXAMPLE-INK",
          "name": "Ink",
          "price_cents": 1200,
          "stock": 5,
          "option_value_ids": [],
          "option_selections": {"Color": "Ink"}
        }
      ]
    }
  ]
}
```

Preview validates and rolls back all writes. Apply validates every row before committing any row. See [docs/MERCHANT.md](docs/MERCHANT.md) for the complete API and [docs/API.md](docs/API.md) for the buyer contract.

## Configuration

Copy `.env.example` as a starting point, but inject real secrets through your process manager rather than committing a `.env` file.

| Variable | Default | Purpose |
| --- | --- | --- |
| `APP_ENV` | `development` | `development` or `production` |
| `TELEGRAM_BOT_TOKEN` | empty | Secret bot token; required in production |
| `DATABASE_PATH` | environment-specific | Separate development/production SQLite paths |
| `SESSION_TTL_SECONDS` | `3600` | Server session lifetime |
| `TELEGRAM_AUTH_MAX_AGE_SECONDS` | `300` | Maximum initData age and replay window |
| `ALLOW_DEMO_AUTH` | `false` | Demo login flag; still requires development |
| `SEED_DEMO_DATA` | development default | Synthetic seed; forbidden in production |
| `PAYMENT_MODE` | `none` | `none`, `simulator`, `manual`, or `synthetic_webhook` |
| `PAYMENT_RESERVATION_SECONDS` | `900` | Pending order stock reservation lifetime |
| `CHECKOUT_QUOTE_SECONDS` | `300` | Quote lifetime |
| `SYNTHETIC_WEBHOOK_SECRET` | empty | Development synthetic webhook signing secret |
| `MERCHANT_TELEGRAM_IDS` | empty | Staff Telegram ID allowlist |
| `STORE_NAME` | `Mini Market` | Owner-configurable brand |
| `STORE_CURRENCY` | `USD` | `USD`, `EUR`, or `GBP` display currency |
| `STORE_LOCALE` | `en-US` | Display locale |
| `MAX_REQUEST_BYTES` | `1048576` | Request body limit |
| `RATE_LIMIT_REQUESTS` | `60` | Per-process write rate limit |
| `RATE_LIMIT_WINDOW_SECONDS` | `60` | Rate limit window |
| `FRONTEND_DIST` | empty | Optional built frontend directory |

## Data lifecycle, migration, and backup

Schema version 3 adds complete quote/item identity snapshots, stock versions and idempotent adjustment audit fields, plus delivery-review markers. Existing version 1/2 databases are migrated at startup; unsupported future versions are refused before migration. A legacy order whose delivery snapshot was genuinely not recorded is marked `delivery_review_required` instead of being given a fabricated blank address, and fulfilment is blocked until an operator repairs and reviews that snapshot. Production startup refuses databases containing demo users or reserved synthetic products.

```bash
make expire                       # release expired reservations now
make backup DEST=./backup.sqlite3
make restore SOURCE=./backup.sqlite3  # explicit --yes in the Makefile
make reset-db                     # development only; destructive
```

The equivalent Python entry points are in `scripts/`. Backup and restore are tested against synthetic databases. Use your deployment’s encrypted backup and restore procedure for real data.

## Security and privacy notes

- Telegram `initDataUnsafe` is never trusted. Hash format, signature, age, duplicate fields, and replay are checked before identity is used.
- Session tokens are random and only SHA-256 digests are stored. Expiry, logout revocation, production demo-token rejection, and per-request merchant allowlist checks are enforced.
- Checkout address drafts are user-scoped and erased on logout, current-session expiry, and account switch; late logout, login, and old-session 401 responses cannot overwrite a newer session or erase its draft. Pending recovery records omit address PII.
- Demo and production databases are separate by default. Production refuses demo data and does not seed the synthetic catalog.
- Request models reject unknown fields, enforce bounds and whitespace rules, and validation errors do not echo input values.
- Security headers include a Telegram-compatible CSP `frame-ancestors`; the official Telegram script is loaded from Telegram and is not redistributed.
- Rate limiting is per process and intended as a starter safeguard, not a distributed production rate limiter.
- Synthetic data only: no analytics, advertising SDKs, real customer records, private media, or production credentials.
- SQLite is suitable for a starter and low-traffic deployment, not a high-concurrency production deployment.

See [docs/SECURITY.md](docs/SECURITY.md) for the threat model and [docs/PERFORMANCE.md](docs/PERFORMANCE.md) for measured tradeoffs.

## Verification

```bash
uv run pytest
npm run lint
npm run build
npm run test:e2e
```

In local verification, `uv run pytest` passes **61 tests**, `npm run test:e2e` passes **23 Chromium scenarios** (16 general/simulator, 5 auth race regressions with controlled responses, and 2 manual-payment), and `npm run screenshots` passes **2 screenshot scenarios**. The tests exercise real application code and real browser entry points: complete quote identity/option/currency repricing, rollback, concurrent stock, optimistic adjustment replay, idempotency and restart recovery, staff revocation, delivery persistence and legacy review, atomic expiry/cancellation/late events and competing workers, payment success/failure/replay, canonical Telegram replay rejection, demo→production isolation, every merchant route's buyer authorization, merchant editing/import, migration/backup, stale responses, lost checkout and stock-adjustment responses, consecutive/manual purchases, 51+ pagination, USD→EUR restart with per-currency revenue and saved-currency history, delayed old-session 401 isolation with a current-session control, responsive UI, and a labeled synthetic Telegram bridge.

`npm audit` and `uv run pip-audit -r /tmp/telegram-commerce-runtime-requirements.txt` both report no known vulnerabilities after the locked FastAPI/Starlette and Vue/tooling upgrades. The two TestClient deprecation warnings are non-failing upstream warnings; they are not hidden.

A live Telegram bot/client test is intentionally not part of CI because it requires a real bot, user session, and external Telegram service. Follow the connection steps above to perform that test manually. Automated tests do not require real Telegram, payment, model, or other external network services.

See [the CI workflow](.github/workflows/ci.yml) for automated checks and [the verification report](docs/AUDIT.md) for local results and limitations.

## Customize the store

- Manage products, variants, prices, stock, and shipping through the merchant UI/API instead of editing Python seed source.
- Replace synthetic SVG assets in `public/assets/products/` with appropriately licensed original assets, or run `npm run assets` to regenerate the synthetic set.
- Change branding, currency, locale, and Telegram colors in configuration and `src/telegram.ts` / `src/styles.css`.
- Replace the payment adapter and implement production webhooks before accepting real orders.
- Use a managed PostgreSQL database and an appropriate transaction/locking strategy if you outgrow SQLite’s single-writer model.
- Add localization, tax calculation, shipping integrations, and fulfillment workflows as required by your shop.

## License

Original application code and synthetic vector assets are available under the [MIT License](LICENSE). See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for dependency licenses and asset notes. Third-party packages retain their own licenses.
