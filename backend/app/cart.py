from datetime import datetime, timezone
import sqlite3

from .db import Database
from .errors import ApiError


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def cart_rows(connection: sqlite3.Connection, user_id: int) -> list[sqlite3.Row]:
    return connection.execute(
        """SELECT ci.id AS cart_item_id, ci.quantity, v.id AS variant_id, v.sku, v.name AS variant_name,
        v.price_cents, v.stock, v.active AS variant_active, p.id AS product_id, p.name AS product_name,
        p.slug AS product_slug, p.image_emoji, p.image_urls, p.active AS product_active
        FROM cart_items ci JOIN variants v ON v.id = ci.variant_id
        JOIN products p ON p.id = v.product_id WHERE ci.user_id = ? ORDER BY ci.id""",
        (user_id,),
    ).fetchall()


def variant_option_snapshots(connection: sqlite3.Connection, variant_ids: list[int]) -> dict[int, list[dict]]:
    if not variant_ids:
        return {}
    placeholders = ",".join("?" for _ in variant_ids)
    rows = connection.execute(
        f"""SELECT viv.variant_id, po.id AS option_id, po.name AS option_name,
        ov.id AS value_id, ov.label AS value_label
        FROM variant_option_values viv
        JOIN option_values ov ON ov.id = viv.option_value_id
        JOIN product_options po ON po.id = ov.option_id
        WHERE viv.variant_id IN ({placeholders})
        ORDER BY viv.variant_id, po.id, ov.id""",
        variant_ids,
    ).fetchall()
    result: dict[int, list[dict]] = {}
    for row in rows:
        result.setdefault(row["variant_id"], []).append({
            "option_id": row["option_id"],
            "option_name": row["option_name"],
            "value_id": row["value_id"],
            "value_label": row["value_label"],
        })
    return result


def _cart_with_connection(connection: sqlite3.Connection, user_id: int) -> dict:
    items = []
    subtotal = 0
    total_items = 0
    for row in cart_rows(connection, user_id):
        line_total = row["price_cents"] * row["quantity"]
        subtotal += line_total
        total_items += row["quantity"]
        items.append(
            {
                "id": row["cart_item_id"], "variant_id": row["variant_id"], "quantity": row["quantity"],
                "product_name": row["product_name"], "product_slug": row["product_slug"],
                "variant_name": row["variant_name"], "sku": row["sku"], "image_emoji": row["image_emoji"],
                "unit_price_cents": row["price_cents"], "line_total_cents": line_total, "stock": row["stock"],
            }
        )
    return {"items": items, "subtotal_cents": subtotal, "total_items": total_items}


def get_cart(db: Database, user_id: int) -> dict:
    with db.read() as connection:
        return _cart_with_connection(connection, user_id)


def add_cart_item(db: Database, user_id: int, variant_id: int, quantity: int) -> dict:
    with db.write(immediate=True) as connection:
        variant = connection.execute(
            """SELECT v.*, p.active FROM variants v JOIN products p ON p.id = v.product_id
            WHERE v.id = ? AND p.active = 1 AND v.active = 1""",
            (variant_id,),
        ).fetchone()
        if variant is None:
            raise ApiError(404, "Product variant not found")
        existing = connection.execute(
            "SELECT * FROM cart_items WHERE user_id = ? AND variant_id = ?", (user_id, variant_id)
        ).fetchone()
        if existing is None:
            line_count = connection.execute(
                "SELECT COUNT(*) FROM cart_items WHERE user_id = ?", (user_id,)
            ).fetchone()[0]
            if line_count >= 100:
                raise ApiError(422, "Cart cannot contain more than 100 lines", code="validation_error")
        new_quantity = quantity + (existing["quantity"] if existing else 0)
        if new_quantity > 20:
            raise ApiError(422, "Cart quantity cannot exceed 20 per variant", code="validation_error")
        if new_quantity > variant["stock"]:
            raise ApiError(409, f"Only {variant['stock']} units available", code="stock_conflict")
        if existing:
            connection.execute(
                "UPDATE cart_items SET quantity = ?, updated_at = ? WHERE id = ?",
                (new_quantity, _utc_now(), existing["id"]),
            )
        else:
            connection.execute(
                "INSERT INTO cart_items (user_id, variant_id, quantity, updated_at) VALUES (?, ?, ?, ?)",
                (user_id, variant_id, quantity, _utc_now()),
            )
        return _cart_with_connection(connection, user_id)


def update_cart_item(db: Database, user_id: int, item_id: int, quantity: int) -> dict:
    with db.write(immediate=True) as connection:
        item = connection.execute("SELECT * FROM cart_items WHERE id = ? AND user_id = ?", (item_id, user_id)).fetchone()
        if item is None:
            raise ApiError(404, "Cart item not found")
        if quantity == 0:
            connection.execute("DELETE FROM cart_items WHERE id = ?", (item_id,))
            return _cart_with_connection(connection, user_id)
        variant = connection.execute(
            """SELECT v.stock, v.active AS variant_active, p.active AS product_active
            FROM variants v JOIN products p ON p.id = v.product_id WHERE v.id = ?""",
            (item["variant_id"],),
        ).fetchone()
        if (
            variant is None
            or not variant["variant_active"]
            or not variant["product_active"]
            or quantity > variant["stock"]
        ):
            raise ApiError(409, "Requested quantity exceeds available stock", code="stock_conflict")
        connection.execute(
            "UPDATE cart_items SET quantity = ?, updated_at = ? WHERE id = ?", (quantity, _utc_now(), item_id)
        )
        return _cart_with_connection(connection, user_id)


def remove_cart_item(db: Database, user_id: int, item_id: int) -> dict:
    with db.write(immediate=True) as connection:
        cursor = connection.execute("DELETE FROM cart_items WHERE id = ? AND user_id = ?", (item_id, user_id))
        if cursor.rowcount == 0:
            raise ApiError(404, "Cart item not found")
        return _cart_with_connection(connection, user_id)


def create_address(db: Database, user_id: int, payload: dict) -> dict:
    with db.write(immediate=True) as connection:
        cursor = connection.execute(
            """INSERT INTO addresses
            (user_id, full_name, street, city, postal_code, country, phone, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                user_id, payload["full_name"].strip(), payload["street"].strip(), payload["city"].strip(),
                payload["postal_code"].strip(), payload["country"].strip(), payload.get("phone"), _utc_now(),
            ),
        )
        return dict(connection.execute("SELECT * FROM addresses WHERE id = ?", (cursor.lastrowid,)).fetchone())


def list_addresses(db: Database, user_id: int) -> list[dict]:
    with db.read() as connection:
        return [dict(row) for row in connection.execute(
            "SELECT * FROM addresses WHERE user_id = ? ORDER BY id DESC", (user_id,)
        ).fetchall()]


def list_shipping_methods(db: Database) -> list[dict]:
    with db.read() as connection:
        return [dict(row) for row in connection.execute(
            "SELECT id, name, description, price_cents FROM shipping_methods WHERE active = 1 ORDER BY id"
        ).fetchall()]
