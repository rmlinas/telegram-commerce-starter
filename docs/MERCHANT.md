# Merchant workspace and catalog formats

The merchant interface is available at `/#/merchant` after an authorized staff login. The API is rooted at `/api/merchant` and requires the same Bearer session with `is_staff=true`.

## Daily workflow

1. Open **Merchant** in the navigation.
2. Review overview, low-stock inventory, and orders.
3. Create a product with a category, slug, SKU, price, stock, description, and optional local image path.
4. Use **Edit options / SKU** to edit product details, options, values, variants, SKUs, prices, and activation state. Existing options, values, and variants must be preserved; duplicate option combinations and simultaneous `option_value_ids` plus `option_selections` are rejected. Use the variant stock controls for inventory changes. Full product PUT is locked while any variant has a pending reservation so its identity/history cannot be repurposed; price and stock endpoints remain available.
5. Create or edit categories and shipping methods, or deactivate a product to hide it from the buyer catalog without deleting order history.
6. Use previous/next controls for product and order pages. Search orders by ID, customer, or SKU and filter by status; totals and filters apply across all pages. Review the immutable delivery and item snapshots, confirm manual payment when configured, then fulfil, dispatch, or complete through permitted transitions. Pending orders can be cancelled; paid/fulfilled cancellation requires a separate refund workflow. Orders marked `delivery_review_required` need manual record repair before fulfilment.

The development **Enter merchant demo** identity is only available when demo auth is enabled. Production staff must be Telegram users listed in `MERCHANT_TELEGRAM_IDS`; there is no default administrator. The current allowlist is checked on every request, so revocation affects existing sessions immediately. Production manual payments cannot be enabled without at least one authorized merchant.

## Stock semantics and adjustments

`stock` is the **available** unreserved count. `reserved_stock` is the sum in `pending_payment` orders whose reservation has not been released. `physical_stock = stock + reserved_stock`. Reserving decrements available stock and increments `stock_version`; releasing increments available stock and the version again; paying consumes the reservation without changing available stock.

Every absolute set or delta requires:

```json
{
  "stock_delta": 2,
  "expected_stock_version": 3,
  "adjustment_id": "unique-adjustment-0001"
}
```

Use `stock` instead of `stock_delta` for an absolute available-count set. A stale version returns `409 stock_conflict` and no price/stock part of that request is applied. The same ID/payload replay is safe after a lost response; a different payload with that ID returns `409 adjustment_conflict`. The UI keeps the ID for retry and sends price only when it changed. Inventory events include the actor, request hash, version, available-after, and reserved-after values.

## Product JSON

The create/edit/import models accept a product object with `category_id`, `slug`, `name`, `description`, `image_urls`, `active`, `options`, and `variants`.

For a new option, select values by option name and label through `option_selections`:

```json
{
  "category_id": 1,
  "slug": "example-notebook",
  "name": "Example Notebook",
  "description": "Synthetic merchant example",
  "image_urls": ["/assets/products/cloud-notebook.svg"],
  "active": true,
  "options": [{"name": "Color", "values": [{"label": "Ink"}, {"label": "Sand"}]}],
  "variants": [
    {
      "sku": "EXAMPLE-INK",
      "name": "Ink",
      "price_cents": 1200,
      "stock": 5,
      "option_value_ids": [],
      "option_selections": {"Color": "Ink"}
    },
    {
      "sku": "EXAMPLE-SAND",
      "name": "Sand",
      "price_cents": 1200,
      "stock": 3,
      "option_value_ids": [],
      "option_selections": {"Color": "Sand"}
    }
  ]
}
```

For edits, existing option/value `id` fields and variant `option_value_ids` can be preserved, or the UI can use option names and labels through `option_selections`. Existing options, values, and variants must be preserved; inventory changes must use `PATCH /api/merchant/variants/{variant_id}` rather than silently changing stock through product edit.

## Import preview and atomic apply

Send `{ "products": [ ... ] }` to:

- `POST /api/merchant/import/preview` — validates the complete batch and rolls back all writes;
- `POST /api/merchant/import/apply` — validates the complete batch and commits all writes or none.

The request is limited to 500 products. Duplicate slugs/SKUs, duplicate option combinations, invalid category references, ambiguous or invalid option selections, and invalid variant shapes fail the batch with `422 import_invalid`. Preview does not create products, and the dashboard keeps the original JSON in the editor so **Apply** uses the same validated payload.

## Export

- `GET /api/merchant/export` returns the full nested JSON catalog.
- `GET /api/merchant/export.csv` returns one flat row per variant with product slug/name, category ID, SKU, variant name, price, stock, and active flag.

Exports contain only catalog data, not customer addresses or order history.

## Legacy delivery review and repair

Schema migration refuses unsupported future versions. When an old order has no genuine delivery snapshot, migration preserves that fact with `delivery_review_required=true`; it does not invent an address or make the order fulfillable. To repair one:

1. Back up the database and identify the order and a trustworthy source for its real delivery details.
2. Through a controlled operator migration, replace `delivery_snapshot` with complete JSON containing non-empty `full_name`, `street`, `city`, `postal_code`, and `country`, plus optional `phone`. Do not merely clear the review flag or insert blank values.
3. Restart the application so migration revalidates the snapshot, then manually review the order and its history before fulfilment. Valid complete snapshots clear the flag; incomplete or malformed snapshots remain blocked with `409 delivery_review_required`.
