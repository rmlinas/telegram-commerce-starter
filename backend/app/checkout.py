from datetime import datetime, timezone
import hashlib
import json
import secrets
import time

from .cart import cart_rows, variant_option_snapshots
from .config import Settings
from .db import Database, reserved_stock
from .errors import ApiError, QuoteConflict


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _now() -> int:
    return int(time.time())


def _address_snapshot(value: dict) -> dict:
    result = {key: str(value.get(key) or "").strip() for key in ("full_name", "street", "city", "postal_code", "country", "phone")}
    if any(not result[key] for key in ("full_name", "street", "city", "postal_code", "country")):
        raise ApiError(422, "Complete delivery address is required", code="validation_error")
    return result


def _quote_public(row) -> dict:
    return {
        "quote_id": row["id"],
        "version": row["version"],
        "status": row["status"],
        "items": json.loads(row["items_snapshot"]),
        "address": json.loads(row["address_snapshot"]),
        "shipping_method_id": row["shipping_method_id"],
        "shipping_method_name": row["shipping_method_name"],
        "subtotal_cents": row["subtotal_cents"],
        "shipping_cents": row["shipping_cents"],
        "total_cents": row["total_cents"],
        "currency": row["currency"],
        "can_order": all(
            item.get("active", True) and item["stock"] >= item["quantity"]
            for item in json.loads(row["items_snapshot"])
        ),
        "created_at": row["created_at"],
        "expires_at": row["expires_at"],
    }


def _get_quote(connection, quote_id: str, user_id: int):
    row = connection.execute(
        "SELECT * FROM checkout_quotes WHERE id = ? AND user_id = ?", (quote_id, user_id)
    ).fetchone()
    if row is None:
        raise ApiError(404, "Quote not found")
    return row


def create_quote(db: Database, user_id: int, payload: dict, settings: Settings) -> dict:
    address = _address_snapshot(payload["address"])
    shipping_method_id = payload["shipping_method_id"]
    with db.write(immediate=True) as connection:
        now = _now()
        connection.execute(
            "UPDATE checkout_quotes SET status = 'expired' WHERE user_id = ? AND status = 'open' AND expires_at <= ?",
            (user_id, now),
        )
        shipping = connection.execute(
            "SELECT * FROM shipping_methods WHERE id = ? AND active = 1", (shipping_method_id,)
        ).fetchone()
        if shipping is None:
            raise ApiError(404, "Shipping method not found")
        rows = cart_rows(connection, user_id)
        if not rows:
            raise ApiError(400, "Cart is empty", code="empty_cart")
        if len(rows) > 100:
            raise ApiError(422, "Cart cannot contain more than 100 lines", code="validation_error")
        items = []
        subtotal = 0
        options_by_variant = variant_option_snapshots(connection, [row["variant_id"] for row in rows])
        for row in rows:
            line_total = row["price_cents"] * row["quantity"]
            subtotal += line_total
            items.append(
                {
                    "variant_id": row["variant_id"],
                    "product_id": row["product_id"],
                    "product_slug": row["product_slug"],
                    "product_name": row["product_name"],
                    "variant_name": row["variant_name"],
                    "sku": row["sku"],
                    "options": options_by_variant.get(row["variant_id"], []),
                    "quantity": row["quantity"],
                    "unit_price_cents": row["price_cents"],
                    "line_total_cents": line_total,
                    "stock": row["stock"],
                    "active": bool(row["product_active"] and row["variant_active"]),
                }
            )
        quote_id = secrets.token_urlsafe(24)
        connection.execute(
            """INSERT INTO checkout_quotes
            (id, user_id, address_snapshot, shipping_method_id, shipping_method_name, items_snapshot,
             subtotal_cents, shipping_cents, total_cents, currency, created_at, expires_at, version)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)""",
            (
                quote_id, user_id, json.dumps(address, sort_keys=True), shipping["id"], shipping["name"],
                json.dumps(items, sort_keys=True), subtotal, shipping["price_cents"],
                subtotal + shipping["price_cents"], settings.store_currency, now, now + settings.checkout_quote_seconds,
            ),
        )
        return _quote_public(_get_quote(connection, quote_id, user_id))


def _quote_matches(connection, quote, rows, shipping, currency: str) -> bool:
    quoted_items = json.loads(quote["items_snapshot"])
    if len(rows) != len(quoted_items) or quote["shipping_method_id"] != shipping["id"]:
        return False
    if quote["currency"] != currency:
        return False
    if quote["shipping_cents"] != shipping["price_cents"] or quote["shipping_method_name"] != shipping["name"]:
        return False
    by_variant = {row["variant_id"]: row for row in rows}
    options_by_variant = variant_option_snapshots(connection, list(by_variant))
    for item in quoted_items:
        row = by_variant.get(item["variant_id"])
        if row is None:
            return False
        if not row["product_active"] or not row["variant_active"]:
            return False
        material_fields = (
            ("product_id", row["product_id"]),
            ("product_slug", row["product_slug"]),
            ("product_name", row["product_name"]),
            ("variant_name", row["variant_name"]),
            ("sku", row["sku"]),
            ("quantity", row["quantity"]),
            ("unit_price_cents", row["price_cents"]),
            ("stock", row["stock"]),
            ("options", options_by_variant.get(row["variant_id"], [])),
        )
        if any(item.get(field) != current for field, current in material_fields):
            return False
    return True


def _request_hash(payload: dict, settings: Settings) -> str:
    value = {
        "quote_id": payload["quote_id"], "seen_total_cents": payload["seen_total_cents"],
        "seen_version": payload["seen_version"], "payment_mode": settings.payment_mode,
    }
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode("utf-8")).hexdigest()


def create_order(
    db: Database, user_id: int, payload: dict, idempotency_key: str, settings: Settings
) -> dict:
    request_hash = _request_hash(payload, settings)
    try:
        with db.write(immediate=True) as connection:
            existing = connection.execute(
                "SELECT * FROM orders WHERE user_id = ? AND idempotency_key = ?", (user_id, idempotency_key)
            ).fetchone()
            if existing is not None:
                if existing["request_hash"] != request_hash:
                    raise ApiError(409, "Idempotency key was already used with a different request", code="idempotency_conflict")
                return _order_with_connection(connection, existing["id"], user_id)
            if not settings.payment_workflow_configured:
                raise ApiError(503, "No usable payment workflow is configured", code="payment_not_configured")
            quote = _get_quote(connection, payload["quote_id"], user_id)
            if quote["status"] != "open" or quote["expires_at"] <= _now():
                raise QuoteConflict(
                    json.loads(quote["address_snapshot"]), quote["shipping_method_id"], "Quote expired; review a new quote"
                )
            if quote["version"] != payload["seen_version"] or quote["total_cents"] != payload["seen_total_cents"]:
                raise ApiError(
                    409, "Quote version or seen total does not match; reconfirm the quote",
                    code="quote_conflict", extra={"quote": _quote_public(quote)},
                )
            shipping = connection.execute(
                "SELECT * FROM shipping_methods WHERE id = ? AND active = 1", (quote["shipping_method_id"],)
            ).fetchone()
            if shipping is None:
                raise QuoteConflict(
                    json.loads(quote["address_snapshot"]), quote["shipping_method_id"], "Shipping method changed; review a new quote"
                )
            rows = cart_rows(connection, user_id)
            if not _quote_matches(connection, quote, rows, shipping, settings.store_currency):
                raise QuoteConflict(
                    json.loads(quote["address_snapshot"]), quote["shipping_method_id"],
                    "Cart, price, stock, or shipping changed; review the refreshed quote",
                )
            quoted_items = json.loads(quote["items_snapshot"])
            if any(not item.get("active", True) or item["stock"] < item["quantity"] for item in quoted_items):
                raise QuoteConflict(
                    json.loads(quote["address_snapshot"]), quote["shipping_method_id"], "Availability changed; review a new quote"
                )
            address = json.loads(quote["address_snapshot"])
            address_id = connection.execute(
                """INSERT INTO addresses
                (user_id, full_name, street, city, postal_code, country, phone, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    user_id, address["full_name"], address["street"], address["city"], address["postal_code"],
                    address["country"], address.get("phone"), _utc_now(),
                ),
            ).lastrowid
            for item in quoted_items:
                updated = connection.execute(
                    """UPDATE variants SET stock = stock - ?, stock_version = stock_version + 1
                    WHERE id = ? AND stock >= ? AND active = 1""",
                    (item["quantity"], item["variant_id"], item["quantity"]),
                )
                if updated.rowcount != 1:
                    raise QuoteConflict(address, quote["shipping_method_id"], "Stock changed during checkout")
                current = connection.execute(
                    "SELECT stock, stock_version FROM variants WHERE id = ?", (item["variant_id"],)
                ).fetchone()
                reserved_after = reserved_stock(connection, item["variant_id"]) + item["quantity"]
                connection.execute(
                    """INSERT INTO inventory_events
                    (variant_id, delta, reason, stock_version, available_after, reserved_after, actor_user_id, created_at)
                    VALUES (?, ?, 'order_reserved', ?, ?, ?, ?, ?)""",
                    (
                        item["variant_id"], -item["quantity"], current["stock_version"], current["stock"],
                        reserved_after, user_id, _utc_now(),
                    ),
                )
            cursor = connection.execute(
                """INSERT INTO orders
                (user_id, status, subtotal_cents, shipping_cents, total_cents, idempotency_key, request_hash,
                 address_id, delivery_snapshot, shipping_method_id, shipping_method_name, currency, quote_id,
                 quote_version, expires_at, stock_state, created_at)
                VALUES (?, 'pending_payment', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'reserved', ?)""",
                (
                    user_id, quote["subtotal_cents"], quote["shipping_cents"], quote["total_cents"], idempotency_key,
                    request_hash, address_id, json.dumps(address, sort_keys=True), shipping["id"], shipping["name"],
                    quote["currency"], quote["id"], quote["version"], _now() + settings.payment_reservation_seconds, _utc_now(),
                ),
            )
            order_id = cursor.lastrowid
            for item in quoted_items:
                connection.execute(
                    """INSERT INTO order_items
                    (order_id, variant_id, product_id, sku, product_slug, option_snapshot,
                     product_name, variant_name, quantity, unit_price_cents)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        order_id, item["variant_id"], item["product_id"], item["sku"], item["product_slug"],
                        json.dumps(item["options"], sort_keys=True), item["product_name"], item["variant_name"],
                        item["quantity"], item["unit_price_cents"],
                    ),
                )
            connection.execute(
                "UPDATE checkout_quotes SET status = 'consumed' WHERE id = ?", (quote["id"],)
            )
            connection.execute("DELETE FROM cart_items WHERE user_id = ?", (user_id,))
            connection.execute(
                """INSERT INTO order_status_history (order_id, from_status, to_status, reason, actor_user_id, created_at)
                VALUES (?, NULL, 'pending_payment', 'quote_confirmed', ?, ?)""",
                (order_id, user_id, _utc_now()),
            )
            return _order_with_connection(connection, order_id, user_id)
    except QuoteConflict as conflict:
        refreshed = create_quote(
            db, user_id, {"address": conflict.address, "shipping_method_id": conflict.shipping_method_id}, settings
        )
        raise ApiError(409, conflict.detail, code="quote_conflict", extra={"quote": refreshed}) from conflict


def _delivery_snapshot(order) -> tuple[dict, bool]:
    try:
        stored = json.loads(order["delivery_snapshot"] or "{}")
    except (TypeError, json.JSONDecodeError):
        stored = {}
    if not isinstance(stored, dict):
        stored = {}
    delivery = {
        field: stored.get(field) if isinstance(stored.get(field), str) else ""
        for field in ("full_name", "street", "city", "postal_code", "country")
    }
    delivery["phone"] = stored.get("phone") if isinstance(stored.get("phone"), str) else None
    review_required = bool(order["delivery_review_required"]) or any(
        not delivery[field].strip() for field in ("full_name", "street", "city", "postal_code", "country")
    )
    return delivery, review_required


def _stored_options(value) -> list:
    try:
        parsed = json.loads(value or "[]")
    except (TypeError, json.JSONDecodeError):
        return []
    return parsed if isinstance(parsed, list) else []


def _order_from_row(connection, order, items, payment, history) -> dict:
    delivery, delivery_review_required = _delivery_snapshot(order)
    return {
        "id": order["id"], "status": order["status"], "quote_id": order["quote_id"],
        "quote_version": order["quote_version"], "delivery": delivery,
        "delivery_review_required": delivery_review_required, "address_id": order["address_id"],
        "shipping_method_id": order["shipping_method_id"], "shipping_method_name": order["shipping_method_name"],
        "subtotal_cents": order["subtotal_cents"], "shipping_cents": order["shipping_cents"],
        "total_cents": order["total_cents"], "currency": order["currency"], "created_at": order["created_at"],
        "expires_at": order["expires_at"], "reservation_released_at": order["reservation_released_at"],
        "stock_state": order["stock_state"], "cancel_reason": order["cancel_reason"],
        "items": [
            {
                "id": item["id"],
                "variant_id": item["variant_id"],
                "product_id": item["product_id"],
                "sku": item["sku"],
                "product_slug": item["product_slug"],
                "options": _stored_options(item["option_snapshot"]),
                "product_name": item["product_name"],
                "variant_name": item["variant_name"],
                "quantity": item["quantity"],
                "unit_price_cents": item["unit_price_cents"],
                "line_total_cents": item["quantity"] * item["unit_price_cents"],
            }
            for item in items
        ],
        "payment": None if payment is None else {
            "provider": payment["provider"], "status": payment["status"],
            "external_id": payment["external_id"], "event_id": payment["event_id"],
        },
        "status_history": [
            {
                "from_status": entry["from_status"], "to_status": entry["to_status"], "reason": entry["reason"],
                "actor_user_id": entry["actor_user_id"], "created_at": entry["created_at"],
            }
            for entry in history
        ],
    }


def _order_with_connection(connection, order_id: int, user_id: int | None = None) -> dict:
    if user_id is None:
        order = connection.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
    else:
        order = connection.execute("SELECT * FROM orders WHERE id = ? AND user_id = ?", (order_id, user_id)).fetchone()
    if order is None:
        raise ApiError(404, "Order not found")
    items = connection.execute("SELECT * FROM order_items WHERE order_id = ? ORDER BY id", (order_id,)).fetchall()
    payment = connection.execute("SELECT * FROM payments WHERE order_id = ?", (order_id,)).fetchone()
    history = connection.execute(
        "SELECT * FROM order_status_history WHERE order_id = ? ORDER BY id", (order_id,)
    ).fetchall()
    return _order_from_row(connection, order, items, payment, history)


def get_order(db: Database, user_id: int, order_id: int) -> dict:
    expire_pending_orders(db)
    with db.read() as connection:
        return _order_with_connection(connection, order_id, user_id)


def list_orders_page(db: Database, user_id: int, page: int = 1, page_size: int = 50) -> tuple[list[dict], int]:
    expire_pending_orders(db)
    with db.read() as connection:
        total = connection.execute("SELECT COUNT(*) FROM orders WHERE user_id = ?", (user_id,)).fetchone()[0]
        orders = connection.execute(
            "SELECT * FROM orders WHERE user_id = ? ORDER BY id DESC LIMIT ? OFFSET ?",
            (user_id, page_size, (page - 1) * page_size),
        ).fetchall()
        if not orders:
            return [], total
        ids = [order["id"] for order in orders]
        placeholders = ",".join("?" for _ in ids)
        items = connection.execute(
            f"SELECT * FROM order_items WHERE order_id IN ({placeholders}) ORDER BY id", ids
        ).fetchall()
        payments = connection.execute(
            f"SELECT * FROM payments WHERE order_id IN ({placeholders})", ids
        ).fetchall()
        history = connection.execute(
            f"SELECT * FROM order_status_history WHERE order_id IN ({placeholders}) ORDER BY id", ids
        ).fetchall()
        items_by_order: dict[int, list] = {}
        payments_by_order = {payment["order_id"]: payment for payment in payments}
        history_by_order: dict[int, list] = {}
        for item in items:
            items_by_order.setdefault(item["order_id"], []).append(item)
        for entry in history:
            history_by_order.setdefault(entry["order_id"], []).append(entry)
        return [
            _order_from_row(
                connection, order, items_by_order.get(order["id"], []), payments_by_order.get(order["id"]),
                history_by_order.get(order["id"], []),
            )
            for order in orders
        ], total


def list_orders(db: Database, user_id: int) -> list[dict]:
    return list_orders_page(db, user_id)[0]


def _release_stock(connection, order, actor_user_id: int | None = None, now: int | None = None) -> None:
    if order["reservation_released_at"] is not None:
        return
    items = connection.execute("SELECT * FROM order_items WHERE order_id = ?", (order["id"],)).fetchall()
    for item in items:
        reserved_before = reserved_stock(connection, item["variant_id"])
        connection.execute(
            """UPDATE variants SET stock = stock + ?, stock_version = stock_version + 1
            WHERE id = ?""",
            (item["quantity"], item["variant_id"]),
        )
        current = connection.execute(
            "SELECT stock, stock_version FROM variants WHERE id = ?", (item["variant_id"],)
        ).fetchone()
        connection.execute(
            """INSERT INTO inventory_events
            (variant_id, delta, reason, stock_version, available_after, reserved_after, actor_user_id, created_at)
            VALUES (?, ?, 'reservation_released', ?, ?, ?, ?, ?)""",
            (
                item["variant_id"], item["quantity"], current["stock_version"], current["stock"],
                max(0, reserved_before - item["quantity"]), actor_user_id, _utc_now(),
            ),
        )
    connection.execute(
        "UPDATE orders SET reservation_released_at = ?, stock_state = 'released' WHERE id = ?",
        (_now() if now is None else now, order["id"]),
    )


def _consume_stock(connection, order, actor_user_id: int | None) -> None:
    items = connection.execute("SELECT * FROM order_items WHERE order_id = ?", (order["id"],)).fetchall()
    for item in items:
        current = connection.execute(
            "SELECT stock, stock_version FROM variants WHERE id = ?", (item["variant_id"],)
        ).fetchone()
        reserved_after = max(0, reserved_stock(connection, item["variant_id"]) - item["quantity"])
        connection.execute(
            """INSERT INTO inventory_events
            (variant_id, delta, reason, stock_version, available_after, reserved_after, actor_user_id, created_at)
            VALUES (?, 0, 'reservation_consumed', ?, ?, ?, ?, ?)""",
            (
                item["variant_id"], current["stock_version"], current["stock"],
                reserved_after, actor_user_id, _utc_now(),
            ),
        )


def _transition(
    connection, order, target: str, reason: str, actor_user_id: int | None, now: int | None = None
) -> None:
    current_time = _now() if now is None else now
    allowed = {
        "pending_payment": {"paid", "cancelled", "expired"},
        "paid": {"fulfilled"},
        "fulfilled": {"dispatched"},
        "dispatched": {"completed"},
        "completed": set(), "cancelled": set(), "expired": set(),
    }
    if target not in allowed.get(order["status"], set()):
        raise ApiError(409, f"Cannot change order from {order['status']} to {target}", code="invalid_transition")
    if target in {"fulfilled", "dispatched", "completed"}:
        _, review_required = _delivery_snapshot(order)
        if review_required:
            raise ApiError(
                409,
                "Delivery snapshot requires manual review before fulfilment",
                code="delivery_review_required",
            )
    if target in {"cancelled", "expired"}:
        _release_stock(connection, order, actor_user_id, current_time)
    values = {"status": target}
    if target == "paid":
        _consume_stock(connection, order, actor_user_id)
        values["paid_at"] = current_time
        values["stock_state"] = "consumed"
    if target in {"cancelled", "expired"}:
        values["cancelled_at"] = current_time
        values["cancel_reason"] = reason
        values["stock_state"] = "released"
    connection.execute(
        "UPDATE orders SET status = ?, paid_at = COALESCE(?, paid_at), cancelled_at = COALESCE(?, cancelled_at), "
        "cancel_reason = COALESCE(?, cancel_reason), stock_state = ? WHERE id = ?",
        (
            target, values.get("paid_at"), values.get("cancelled_at"), values.get("cancel_reason"),
            values.get("stock_state", order["stock_state"]), order["id"],
        ),
    )
    connection.execute(
        """INSERT INTO order_status_history (order_id, from_status, to_status, reason, actor_user_id, created_at)
        VALUES (?, ?, ?, ?, ?, ?)""",
        (order["id"], order["status"], target, reason, actor_user_id, _utc_now()),
    )


def _expire_order_if_due(connection, order, now: int) -> bool:
    if order["status"] != "pending_payment":
        return False
    if order["expires_at"] is not None and order["expires_at"] > now:
        return False
    _transition(connection, order, "expired", "payment_reservation_expired", None, now)
    return True


def expire_pending_orders(db: Database) -> int:
    with db.write(immediate=True) as connection:
        now = _now()
        orders = connection.execute(
            "SELECT * FROM orders WHERE status = 'pending_payment' AND expires_at IS NOT NULL AND expires_at <= ?",
            (now,),
        ).fetchall()
        for order in orders:
            _transition(connection, order, "expired", "payment_reservation_expired", None, now)
        return len(orders)


def cancel_order(db: Database, user_id: int, order_id: int, reason: str = "buyer_cancelled") -> dict:
    with db.write(immediate=True) as connection:
        order = connection.execute("SELECT * FROM orders WHERE id = ? AND user_id = ?", (order_id, user_id)).fetchone()
        if order is None:
            raise ApiError(404, "Order not found")
        if order["status"] == "expired":
            raise ApiError(409, "Payment reservation expired", code="order_expired")
        now = _now()
        if not _expire_order_if_due(connection, order, now):
            _transition(connection, order, "cancelled", reason, user_id, now)
            return _order_with_connection(connection, order_id, user_id)
    raise ApiError(409, "Payment reservation expired", code="order_expired")


def transition_order(db: Database, order_id: int, target: str, reason: str, actor_user_id: int) -> dict:
    with db.write(immediate=True) as connection:
        order = connection.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
        if order is None:
            raise ApiError(404, "Order not found")
        if order["status"] == "expired":
            raise ApiError(409, "Payment reservation expired", code="order_expired")
        now = _now()
        if not _expire_order_if_due(connection, order, now):
            _transition(connection, order, target, reason, actor_user_id, now)
            return _order_with_connection(connection, order_id)
    raise ApiError(409, "Payment reservation expired", code="order_expired")


def record_payment(
    db: Database, order_id: int, outcome: str, provider: str, external_id: str,
    actor_user_id: int | None = None, event_id: str | None = None,
) -> dict:
    with db.write(immediate=True) as connection:
        order = connection.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
        if order is None:
            raise ApiError(404, "Order not found")
        existing = connection.execute("SELECT * FROM payments WHERE order_id = ?", (order_id,)).fetchone()
        desired_status = "succeeded" if outcome == "succeeded" else "failed"
        if existing is not None:
            if existing["status"] != desired_status or existing["provider"] != provider:
                raise ApiError(409, "A different payment outcome was already recorded", code="payment_conflict")
            if event_id is not None and existing["event_id"] != event_id:
                raise ApiError(409, "A different payment event was already recorded", code="payment_conflict")
            return _order_with_connection(connection, order_id)
        if event_id is not None:
            existing_event = connection.execute("SELECT * FROM payments WHERE event_id = ?", (event_id,)).fetchone()
            if existing_event is not None:
                if existing_event["order_id"] == order_id and existing_event["status"] == desired_status:
                    return _order_with_connection(connection, order_id)
                raise ApiError(409, "Webhook event ID was already used", code="payment_conflict")
        if order["status"] == "expired":
            raise ApiError(409, "Payment reservation expired", code="order_expired")
        if order["status"] != "pending_payment":
            raise ApiError(409, "Order is no longer awaiting payment", code="order_closed")
        now = _now()
        if not _expire_order_if_due(connection, order, now):
            connection.execute(
                """INSERT INTO payments (order_id, provider, external_id, event_id, status, amount_cents, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (order_id, provider, external_id, event_id, desired_status, order["total_cents"], _utc_now()),
            )
            if desired_status == "succeeded":
                _transition(connection, order, "paid", "payment_succeeded", actor_user_id, now)
            else:
                _transition(connection, order, "cancelled", "payment_failed", actor_user_id, now)
            return _order_with_connection(connection, order_id)
    raise ApiError(409, "Payment reservation expired", code="order_expired")
