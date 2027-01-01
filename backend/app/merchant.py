from datetime import datetime, timezone
import hashlib
import json
import sqlite3

from .checkout import _order_from_row, _order_with_connection, transition_order
from .db import Database, reserved_stock
from .errors import ApiError
from .payments import ManualPaymentProvider


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _images(value) -> list[str]:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError:
            return []
    return value if isinstance(value, list) else []


def _variant_inventory(connection: sqlite3.Connection, variant_id: int) -> dict:
    variant = connection.execute("SELECT * FROM variants WHERE id = ?", (variant_id,)).fetchone()
    if variant is None:
        raise ApiError(404, "Variant not found")
    result = dict(variant)
    result["active"] = bool(variant["active"])
    result["option_value_ids"] = [
        row["option_value_id"]
        for row in connection.execute(
            "SELECT option_value_id FROM variant_option_values WHERE variant_id = ? ORDER BY option_value_id",
            (variant_id,),
        ).fetchall()
    ]
    reserved = reserved_stock(connection, variant_id)
    result["reserved_stock"] = reserved
    result["physical_stock"] = result["stock"] + reserved
    return result


def _has_pending_product_reservation(connection: sqlite3.Connection, product_id: int) -> bool:
    return connection.execute(
        """SELECT 1 FROM orders o
        JOIN order_items oi ON oi.order_id = o.id
        JOIN variants v ON v.id = oi.variant_id
        WHERE v.product_id = ? AND o.status = 'pending_payment' AND o.stock_state = 'reserved'
        LIMIT 1""",
        (product_id,),
    ).fetchone() is not None


def _track_variant_combination(seen: set[tuple[int, ...]], value_ids: list[int]) -> None:
    if not value_ids:
        return
    combination = tuple(sorted(value_ids))
    if combination in seen:
        raise ApiError(
            409,
            "Variant option combinations must be unique",
            code="duplicate_variant_options",
        )
    seen.add(combination)


def _validate_product(payload: dict, connection: sqlite3.Connection, product_id: int | None = None) -> None:
    category = connection.execute("SELECT id FROM categories WHERE id = ?", (payload["category_id"],)).fetchone()
    if category is None:
        raise ApiError(422, "Category does not exist", code="validation_error")
    option_names = [option["name"] for option in payload.get("options", [])]
    if len(option_names) != len(set(option_names)):
        raise ApiError(422, "Option names must be unique", code="validation_error")
    for option in payload.get("options", []):
        labels = [value["label"] for value in option["values"]]
        if len(labels) != len(set(labels)):
            raise ApiError(422, "Option values must have unique labels", code="validation_error")
    skus = [variant["sku"] for variant in payload["variants"]]
    if len(skus) != len(set(skus)):
        raise ApiError(422, "Variant SKUs must be unique", code="validation_error")
    for url in payload.get("image_urls", []):
        if len(url) > 500 or not (url.startswith("/assets/") or url.startswith("https://")):
            raise ApiError(422, "Image URLs must be local asset paths or HTTPS URLs", code="validation_error")
    for option in payload.get("options", []):
        if option.get("id") is not None:
            row = connection.execute(
                "SELECT id FROM product_options WHERE id = ? AND product_id = ?", (option["id"], product_id)
            ).fetchone()
            if row is None:
                raise ApiError(422, "Option does not belong to this product", code="validation_error")
        for value in option["values"]:
            if value.get("id") is not None:
                row = connection.execute(
                    "SELECT id FROM option_values WHERE id = ? AND option_id = ?", (value["id"], option["id"])
                ).fetchone()
                if row is None:
                    raise ApiError(422, "Option value does not belong to this option", code="validation_error")


def _resolve_variant_values(connection: sqlite3.Connection, product_id: int, variant: dict) -> list[int]:
    selected_ids = variant["option_value_ids"]
    selections = variant.get("option_selections", {})
    if selected_ids and selections:
        raise ApiError(
            422,
            "Use option_value_ids or option_selections, not both",
            code="validation_error",
        )
    if len(selected_ids) != len(set(selected_ids)):
        raise ApiError(422, "Variant option values must be unique", code="validation_error")
    options = connection.execute(
        "SELECT id, name FROM product_options WHERE product_id = ? ORDER BY id", (product_id,)
    ).fetchall()
    if not options:
        if variant["option_value_ids"] or variant.get("option_selections"):
            raise ApiError(422, "Simple variants cannot have option selections", code="validation_error")
        return []
    if selections:
        if set(selections) != {option["name"] for option in options}:
            raise ApiError(422, "Select one value for every option", code="validation_error")
        resolved = []
        for option in options:
            value = connection.execute(
                "SELECT id FROM option_values WHERE option_id = ? AND label = ?",
                (option["id"], selections[option["name"]]),
            ).fetchone()
            if value is None:
                raise ApiError(422, "Variant option value does not exist", code="validation_error")
            resolved.append(value["id"])
        return resolved
    selected = set(selected_ids)
    if len(selected) != len(options):
        raise ApiError(422, "Each variant must select one value per option", code="validation_error")
    remaining = set(selected)
    for option in options:
        match = None
        for value_id in remaining:
            value = connection.execute(
                "SELECT id FROM option_values WHERE id = ? AND option_id = ?", (value_id, option["id"])
            ).fetchone()
            if value is not None:
                match = value_id
                break
        if match is None:
            raise ApiError(422, "Variant contains a value from another option", code="validation_error")
        remaining.remove(match)
    if remaining:
        raise ApiError(422, "Variant must select exactly one value per option", code="validation_error")
    return list(selected_ids)


def _insert_product(connection: sqlite3.Connection, payload: dict) -> int:
    _validate_product(payload, connection)
    try:
        product_id = connection.execute(
            """INSERT INTO products (category_id, slug, name, description, image_emoji, image_urls, accent, active)
            VALUES (?, ?, ?, ?, '', ?, '#e2e8f0', ?)""",
            (
                payload["category_id"], payload["slug"], payload["name"], payload["description"],
                json.dumps(payload.get("image_urls", [])), int(payload.get("active", True)),
            ),
        ).lastrowid
        option_ids = {}
        value_ids = {}
        for option in payload.get("options", []):
            option_id = connection.execute(
                "INSERT INTO product_options (product_id, name) VALUES (?, ?)", (product_id, option["name"])
            ).lastrowid
            option_ids[option["name"]] = option_id
            for value in option["values"]:
                value_ids[(option["name"], value["label"])] = connection.execute(
                    "INSERT INTO option_values (option_id, label) VALUES (?, ?)", (option_id, value["label"])
                ).lastrowid
        combinations = set()
        for variant in payload["variants"]:
            variant_id = connection.execute(
                """INSERT INTO variants (product_id, sku, name, price_cents, stock)
                VALUES (?, ?, ?, ?, ?)""",
                (product_id, variant["sku"], variant["name"], variant["price_cents"], variant["stock"]),
            ).lastrowid
            resolved = _resolve_variant_values(connection, product_id, variant)
            _track_variant_combination(combinations, resolved)
            for value_id in resolved:
                connection.execute(
                    "INSERT INTO variant_option_values (variant_id, option_value_id) VALUES (?, ?)",
                    (variant_id, value_id),
                )
            connection.execute(
                """INSERT INTO inventory_events
                (variant_id, delta, reason, stock_version, available_after, reserved_after, created_at)
                VALUES (?, ?, 'initial_stock', 1, ?, 0, ?)""",
                (variant_id, variant["stock"], variant["stock"], _utc_now()),
            )
        return product_id
    except sqlite3.IntegrityError as error:
        raise ApiError(409, "Slug, SKU, or option value already exists", code="duplicate_resource") from error


def _product_details(connection: sqlite3.Connection, product_ids: list[int]) -> list[dict]:
    if not product_ids:
        return []
    if len(product_ids) > 500:
        result = []
        for offset in range(0, len(product_ids), 500):
            result.extend(_product_details(connection, product_ids[offset:offset + 500]))
        return result
    placeholders = ",".join("?" for _ in product_ids)
    products = connection.execute(
        f"""SELECT p.*, c.slug AS category_slug, c.name AS category_name FROM products p
        JOIN categories c ON c.id = p.category_id WHERE p.id IN ({placeholders}) ORDER BY p.id""",
        product_ids,
    ).fetchall()
    products_by_id = {product["id"]: product for product in products}
    option_rows = connection.execute(
        f"SELECT * FROM product_options WHERE product_id IN ({placeholders}) ORDER BY id", product_ids
    ).fetchall()
    value_rows = connection.execute(
        f"""SELECT ov.* FROM option_values ov JOIN product_options po ON po.id = ov.option_id
        WHERE po.product_id IN ({placeholders}) ORDER BY ov.id""",
        product_ids,
    ).fetchall()
    variant_rows = connection.execute(
        f"SELECT * FROM variants WHERE product_id IN ({placeholders}) ORDER BY id", product_ids
    ).fetchall()
    variant_value_rows = connection.execute(
        f"""SELECT viv.variant_id, viv.option_value_id FROM variant_option_values viv
        JOIN variants v ON v.id = viv.variant_id WHERE v.product_id IN ({placeholders})
        ORDER BY viv.variant_id, viv.option_value_id""",
        product_ids,
    ).fetchall()
    values_by_option: dict[int, list[dict]] = {}
    for value in value_rows:
        values_by_option.setdefault(value["option_id"], []).append({"id": value["id"], "label": value["label"]})
    options_by_product: dict[int, list[dict]] = {}
    for option in option_rows:
        options_by_product.setdefault(option["product_id"], []).append({
            "id": option["id"], "name": option["name"],
            "values": values_by_option.get(option["id"], []),
        })
    selected_by_variant: dict[int, list[int]] = {}
    for row in variant_value_rows:
        selected_by_variant.setdefault(row["variant_id"], []).append(row["option_value_id"])
    reserved_rows = connection.execute(
        f"""SELECT oi.variant_id, SUM(oi.quantity) AS reserved FROM order_items oi
        JOIN orders o ON o.id = oi.order_id
        WHERE o.status = 'pending_payment' AND o.stock_state = 'reserved'
        AND oi.variant_id IN (SELECT id FROM variants WHERE product_id IN ({placeholders}))
        GROUP BY oi.variant_id""",
        product_ids,
    ).fetchall()
    reserved_by_variant = {row["variant_id"]: row["reserved"] for row in reserved_rows}
    variants_by_product: dict[int, list[dict]] = {}
    for variant in variant_rows:
        reserved = reserved_by_variant.get(variant["id"], 0)
        variants_by_product.setdefault(variant["product_id"], []).append({
            "id": variant["id"], "sku": variant["sku"], "name": variant["name"],
            "price_cents": variant["price_cents"], "stock": variant["stock"],
            "stock_version": variant["stock_version"],
            "reserved_stock": reserved,
            "physical_stock": variant["stock"] + reserved,
            "active": bool(variant["active"]),
            "option_value_ids": selected_by_variant.get(variant["id"], []),
        })
    result = []
    for product_id in product_ids:
        product = products_by_id.get(product_id)
        if product is None:
            continue
        result.append({
            "id": product["id"], "category_id": product["category_id"], "category_slug": product["category_slug"],
            "category_name": product["category_name"], "slug": product["slug"], "name": product["name"],
            "description": product["description"], "image_emoji": product["image_emoji"],
            "image_urls": _images(product["image_urls"]), "accent": product["accent"],
            "active": bool(product["active"]), "options": options_by_product.get(product_id, []),
            "variants": variants_by_product.get(product_id, []),
        })
    return result


def _product_detail(connection: sqlite3.Connection, product_id: int) -> dict:
    products = _product_details(connection, [product_id])
    if not products:
        raise ApiError(404, "Product not found")
    return products[0]


def get_merchant_product(db: Database, product_id: int) -> dict:
    with db.read() as connection:
        return _product_detail(connection, product_id)


def list_merchant_products(db: Database, search: str = "", page: int = 1, page_size: int = 50) -> tuple[list[dict], int]:
    clauses = []
    params: list[object] = []
    if search.strip():
        clauses.append("(LOWER(p.name) LIKE ? OR LOWER(p.slug) LIKE ?)")
        term = f"%{search.strip().lower()}%"
        params.extend([term, term])
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with db.read() as connection:
        total = connection.execute(f"SELECT COUNT(*) FROM products p {where}", params).fetchone()[0]
        rows = connection.execute(
            f"""SELECT p.id FROM products p {where} ORDER BY p.id DESC LIMIT ? OFFSET ?""",
            [*params, page_size, (page - 1) * page_size],
        ).fetchall()
        return _product_details(connection, [row["id"] for row in rows]), total


def create_merchant_product(db: Database, payload: dict) -> dict:
    with db.write(immediate=True) as connection:
        product_id = _insert_product(connection, payload)
        return _product_detail(connection, product_id)


def _update_merchant_product(db: Database, product_id: int, payload: dict) -> dict:
    with db.write(immediate=True) as connection:
        if connection.execute("SELECT 1 FROM products WHERE id = ?", (product_id,)).fetchone() is None:
            raise ApiError(404, "Product not found")
        if _has_pending_product_reservation(connection, product_id):
            raise ApiError(
                409,
                "Product identity is locked while a reservation is pending; use variant price or stock endpoints",
                code="reservation_identity_locked",
            )
        _validate_product(payload, connection, product_id)
        connection.execute(
            """UPDATE products SET category_id = ?, slug = ?, name = ?, description = ?, image_urls = ?, active = ?
            WHERE id = ?""",
            (
                payload["category_id"], payload["slug"], payload["name"], payload["description"],
                json.dumps(payload.get("image_urls", [])), int(payload["active"]), product_id,
            ),
        )
        current_options = {row["id"] for row in connection.execute(
            "SELECT id FROM product_options WHERE product_id = ?", (product_id,)
        )}
        submitted_option_ids = {option["id"] for option in payload.get("options", []) if option.get("id") is not None}
        if not current_options.issubset(submitted_option_ids):
            raise ApiError(409, "Existing options must be preserved during edit", code="validation_error")
        for option in payload.get("options", []):
            if option.get("id") is None:
                option_id = connection.execute(
                    "INSERT INTO product_options (product_id, name) VALUES (?, ?)", (product_id, option["name"])
                ).lastrowid
            else:
                option_id = option["id"]
                connection.execute("UPDATE product_options SET name = ? WHERE id = ?", (option["name"], option_id))
            current_values = {row["id"] for row in connection.execute(
                "SELECT id FROM option_values WHERE option_id = ?", (option_id,)
            )}
            submitted_values = {value["id"] for value in option["values"] if value.get("id") is not None}
            if not current_values.issubset(submitted_values):
                raise ApiError(409, "Existing option values must be preserved during edit", code="validation_error")
            for value in option["values"]:
                if value.get("id") is None:
                    connection.execute("INSERT INTO option_values (option_id, label) VALUES (?, ?)", (option_id, value["label"]))
                else:
                    connection.execute("UPDATE option_values SET label = ? WHERE id = ?", (value["label"], value["id"]))
        current_variants = {row["id"] for row in connection.execute(
            "SELECT id FROM variants WHERE product_id = ?", (product_id,)
        )}
        submitted_variant_ids = {variant["id"] for variant in payload["variants"] if variant.get("id") is not None}
        if not current_variants.issubset(submitted_variant_ids):
            raise ApiError(409, "Existing variants must be preserved during edit", code="validation_error")
        combinations = set()
        for variant in payload["variants"]:
            if variant.get("id") is None:
                variant_id = connection.execute(
                    """INSERT INTO variants (product_id, sku, name, price_cents, stock)
                    VALUES (?, ?, ?, ?, ?)""",
                    (product_id, variant["sku"], variant["name"], variant["price_cents"], variant["stock"]),
                ).lastrowid
                connection.execute(
                    """INSERT INTO inventory_events
                    (variant_id, delta, reason, stock_version, available_after, reserved_after, created_at)
                    VALUES (?, ?, 'initial_stock', 1, ?, 0, ?)""",
                    (variant_id, variant["stock"], variant["stock"], _utc_now()),
                )
            else:
                variant_id = variant["id"]
                existing = connection.execute("SELECT * FROM variants WHERE id = ? AND product_id = ?", (variant_id, product_id)).fetchone()
                if existing is None:
                    raise ApiError(422, "Variant does not belong to this product", code="validation_error")
                if existing["stock"] != variant["stock"]:
                    raise ApiError(409, "Use the stock adjustment endpoint for inventory changes", code="stock_conflict")
                connection.execute(
                    "UPDATE variants SET sku = ?, name = ?, price_cents = ? WHERE id = ?",
                    (variant["sku"], variant["name"], variant["price_cents"], variant_id),
                )
            resolved = _resolve_variant_values(connection, product_id, variant)
            _track_variant_combination(combinations, resolved)
            connection.execute("DELETE FROM variant_option_values WHERE variant_id = ?", (variant_id,))
            for value_id in resolved:
                connection.execute(
                    "INSERT INTO variant_option_values (variant_id, option_value_id) VALUES (?, ?)", (variant_id, value_id)
                )
        return _product_detail(connection, product_id)


def update_merchant_product(db: Database, product_id: int, payload: dict) -> dict:
    try:
        return _update_merchant_product(db, product_id, payload)
    except sqlite3.IntegrityError as error:
        raise ApiError(409, "Slug, SKU, or option value already exists", code="duplicate_resource") from error


def set_product_active(db: Database, product_id: int, active: bool) -> dict:
    with db.write(immediate=True) as connection:
        cursor = connection.execute("UPDATE products SET active = ? WHERE id = ?", (int(active), product_id))
        if cursor.rowcount == 0:
            raise ApiError(404, "Product not found")
        return _product_detail(connection, product_id)


def update_variant(db: Database, variant_id: int, payload: dict, actor_user_id: int) -> dict:
    with db.write(immediate=True) as connection:
        variant = connection.execute("SELECT * FROM variants WHERE id = ?", (variant_id,)).fetchone()
        if variant is None:
            raise ApiError(404, "Variant not found")
        stock_operation = payload.get("stock") is not None or payload.get("stock_delta") is not None
        request_hash = None
        if stock_operation:
            adjustment_id = payload["adjustment_id"]
            request_hash = hashlib.sha256(
                json.dumps(payload, sort_keys=True).encode("utf-8")
            ).hexdigest()
            existing = connection.execute(
                "SELECT * FROM inventory_events WHERE adjustment_id = ?", (adjustment_id,)
            ).fetchone()
            if existing is not None:
                if existing["variant_id"] != variant_id or existing["request_hash"] != request_hash:
                    raise ApiError(
                        409,
                        "Adjustment ID was already used with a different request",
                        code="adjustment_conflict",
                    )
                return _variant_inventory(connection, variant_id)
            if variant["stock_version"] != payload["expected_stock_version"]:
                raise ApiError(
                    409,
                    "Stock version is stale; refresh the variant before adjusting it",
                    code="stock_conflict",
                    extra={"variant": _variant_inventory(connection, variant_id)},
                )
        new_stock = variant["stock"]
        reason = None
        if payload.get("stock") is not None:
            new_stock = payload["stock"]
            reason = "merchant_stock_set"
        elif payload.get("stock_delta") is not None:
            new_stock += payload["stock_delta"]
            reason = "merchant_stock_adjustment"
        if new_stock < 0 or new_stock > 1_000_000:
            raise ApiError(409, "Stock must be between 0 and 1000000", code="stock_conflict")
        if reason is not None:
            updated = connection.execute(
                """UPDATE variants SET stock = ?, stock_version = stock_version + 1
                WHERE id = ? AND stock_version = ?""",
                (new_stock, variant_id, payload["expected_stock_version"]),
            )
            if updated.rowcount != 1:
                raise ApiError(409, "Stock changed during adjustment", code="stock_conflict")
            reserved = reserved_stock(connection, variant_id)
            connection.execute(
                """INSERT INTO inventory_events
                (variant_id, delta, reason, adjustment_id, request_hash, stock_version,
                 available_after, reserved_after, actor_user_id, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    variant_id,
                    new_stock - variant["stock"],
                    reason,
                    payload["adjustment_id"],
                    request_hash,
                    variant["stock_version"] + 1,
                    new_stock,
                    reserved,
                    actor_user_id,
                    _utc_now(),
                ),
            )
        if payload.get("price_cents") is not None:
            connection.execute(
                "UPDATE variants SET price_cents = ? WHERE id = ?",
                (payload["price_cents"], variant_id),
            )
        return _variant_inventory(connection, variant_id)


def create_category(db: Database, payload: dict) -> dict:
    with db.write(immediate=True) as connection:
        try:
            cursor = connection.execute(
                "INSERT INTO categories (slug, name, description) VALUES (?, ?, ?)",
                (payload["slug"], payload["name"], payload["description"]),
            )
        except sqlite3.IntegrityError as error:
            raise ApiError(409, "Category slug already exists", code="duplicate_resource") from error
        return dict(connection.execute("SELECT * FROM categories WHERE id = ?", (cursor.lastrowid,)).fetchone())


def update_category(db: Database, category_id: int, payload: dict) -> dict:
    with db.write(immediate=True) as connection:
        try:
            cursor = connection.execute(
                "UPDATE categories SET slug = ?, name = ?, description = ? WHERE id = ?",
                (payload["slug"], payload["name"], payload["description"], category_id),
            )
        except sqlite3.IntegrityError as error:
            raise ApiError(409, "Category slug already exists", code="duplicate_resource") from error
        if cursor.rowcount == 0:
            raise ApiError(404, "Category not found")
        return dict(connection.execute("SELECT * FROM categories WHERE id = ?", (category_id,)).fetchone())


def create_shipping_method(db: Database, payload: dict) -> dict:
    with db.write(immediate=True) as connection:
        cursor = connection.execute(
            "INSERT INTO shipping_methods (name, description, price_cents, active) VALUES (?, ?, ?, ?)",
            (payload["name"], payload["description"], payload["price_cents"], int(payload["active"])),
        )
        return dict(connection.execute("SELECT * FROM shipping_methods WHERE id = ?", (cursor.lastrowid,)).fetchone())


def update_shipping_method(db: Database, method_id: int, payload: dict) -> dict:
    with db.write(immediate=True) as connection:
        cursor = connection.execute(
            "UPDATE shipping_methods SET name = ?, description = ?, price_cents = ?, active = ? WHERE id = ?",
            (payload["name"], payload["description"], payload["price_cents"], int(payload["active"]), method_id),
        )
        if cursor.rowcount == 0:
            raise ApiError(404, "Shipping method not found")
        return dict(connection.execute("SELECT * FROM shipping_methods WHERE id = ?", (method_id,)).fetchone())


def list_merchant_shipping(db: Database) -> list[dict]:
    with db.read() as connection:
        return [dict(row) for row in connection.execute("SELECT * FROM shipping_methods ORDER BY id")]


def import_products(db: Database, payload: dict, apply: bool) -> dict:
    with db.write(immediate=True) as connection:
        try:
            ids = [_insert_product(connection, product) for product in payload["products"]]
            if not apply:
                connection.rollback()
            return {"valid": True, "applied": apply, "product_count": len(ids), "product_ids": ids if apply else []}
        except ApiError as error:
            raise ApiError(422, "Import validation failed; no products were written", code="import_invalid", extra={"reason": error.detail}) from error
        except sqlite3.IntegrityError as error:
            raise ApiError(422, "Import validation failed; no products were written", code="import_invalid") from error


def export_products(db: Database) -> list[dict]:
    with db.read() as connection:
        ids = [row["id"] for row in connection.execute("SELECT id FROM products ORDER BY id")]
        return _product_details(connection, ids)


def export_rows(db: Database) -> list[dict]:
    rows = []
    for product in export_products(db):
        for variant in product["variants"]:
            rows.append({
                "product_slug": product["slug"], "product_name": product["name"], "category_id": product["category_id"],
                "sku": variant["sku"], "variant_name": variant["name"], "price_cents": variant["price_cents"],
                "stock": variant["stock"], "active": int(product["active"]),
            })
    return rows


def merchant_orders_page(
    db: Database, search: str = "", status: str = "", page: int = 1, page_size: int = 50
) -> tuple[list[dict], int]:
    clauses = []
    params: list[object] = []
    if status:
        clauses.append("o.status = ?")
        params.append(status)
    if search.strip():
        clauses.append(
            """(CAST(o.id AS TEXT) LIKE ? OR o.delivery_snapshot LIKE ?
            OR EXISTS (SELECT 1 FROM users u WHERE u.id = o.user_id
                AND (LOWER(u.first_name) LIKE ? OR LOWER(u.username) LIKE ?))
            OR EXISTS (SELECT 1 FROM order_items oi WHERE oi.order_id = o.id
                AND (LOWER(oi.sku) LIKE ? OR LOWER(oi.product_name) LIKE ?)))"""
        )
        term = f"%{search.strip().lower()}%"
        params.extend([term, term, term, term, term, term])
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with db.read() as connection:
        total = connection.execute(f"SELECT COUNT(*) FROM orders o {where}", params).fetchone()[0]
        orders = connection.execute(
            f"SELECT o.* FROM orders o {where} ORDER BY o.id DESC LIMIT ? OFFSET ?",
            [*params, page_size, (page - 1) * page_size],
        ).fetchall()
        if not orders:
            return [], total
        ids = [order["id"] for order in orders]
        placeholders = ",".join("?" for _ in ids)
        items = connection.execute(f"SELECT * FROM order_items WHERE order_id IN ({placeholders}) ORDER BY id", ids).fetchall()
        payments = connection.execute(f"SELECT * FROM payments WHERE order_id IN ({placeholders})", ids).fetchall()
        history = connection.execute(f"SELECT * FROM order_status_history WHERE order_id IN ({placeholders}) ORDER BY id", ids).fetchall()
        user_ids = list({order["user_id"] for order in orders})
        user_placeholders = ",".join("?" for _ in user_ids)
        buyers = connection.execute(
            f"SELECT id, first_name, username FROM users WHERE id IN ({user_placeholders})", user_ids
        ).fetchall()
        items_by_order: dict[int, list] = {}
        history_by_order: dict[int, list] = {}
        payments_by_order = {payment["order_id"]: payment for payment in payments}
        buyers_by_id = {buyer["id"]: buyer for buyer in buyers}
        for item in items:
            items_by_order.setdefault(item["order_id"], []).append(item)
        for entry in history:
            history_by_order.setdefault(entry["order_id"], []).append(entry)
        result = []
        for order in orders:
            item = _order_from_row(
                connection, order, items_by_order.get(order["id"], []), payments_by_order.get(order["id"]),
                history_by_order.get(order["id"], []),
            )
            buyer = buyers_by_id.get(order["user_id"])
            item["buyer"] = {"first_name": buyer["first_name"], "username": buyer["username"]} if buyer else None
            result.append(item)
        return result, total


def merchant_order_detail(db: Database, order_id: int) -> dict:
    with db.read() as connection:
        item = _order_with_connection(connection, order_id)
        buyer = connection.execute("SELECT first_name, username FROM users WHERE id = (SELECT user_id FROM orders WHERE id = ?)", (order_id,)).fetchone()
        item["buyer"] = dict(buyer) if buyer else None
        return item


def merchant_order_status(db: Database, order_id: int, target: str, reason: str | None, actor_id: int) -> dict:
    return transition_order(db, order_id, target, reason or f"merchant_{target}", actor_id)


def merchant_payment(db: Database, order_id: int, outcome: str, actor_id: int) -> dict:
    return ManualPaymentProvider().confirm(db, order_id, actor_id, outcome)


def merchant_overview(db: Database) -> dict:
    with db.read() as connection:
        products = connection.execute("SELECT COUNT(*) FROM products WHERE active = 1").fetchone()[0]
        low_stock = connection.execute("SELECT COUNT(*) FROM variants WHERE stock <= 3 AND active = 1").fetchone()[0]
        pending = connection.execute("SELECT COUNT(*) FROM orders WHERE status = 'pending_payment'").fetchone()[0]
        revenue = connection.execute(
            """SELECT currency, SUM(total_cents) AS total_cents FROM orders
            WHERE status IN ('paid', 'fulfilled', 'dispatched', 'completed')
            GROUP BY currency ORDER BY currency"""
        ).fetchall()
        return {
            "active_products": products,
            "low_stock_variants": low_stock,
            "pending_orders": pending,
            "revenue_by_currency": [dict(row) for row in revenue],
        }


def inventory_summary(db: Database, threshold: int = 3) -> list[dict]:
    with db.read() as connection:
        return [dict(row) for row in connection.execute(
            """SELECT v.id AS variant_id, v.sku, v.name AS variant_name, v.stock, p.name AS product_name
            FROM variants v JOIN products p ON p.id = v.product_id
            WHERE v.stock <= ? AND v.active = 1 AND p.active = 1 ORDER BY v.stock, v.id""",
            (threshold,),
        ).fetchall()]
