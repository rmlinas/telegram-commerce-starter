import json
import sqlite3

from .db import Database
from .errors import ApiError


def _images(value: str) -> list[str]:
    try:
        parsed = json.loads(value or "[]")
        return parsed if isinstance(parsed, list) else []
    except (TypeError, json.JSONDecodeError):
        return []


def list_categories(db: Database) -> list[dict]:
    with db.read() as connection:
        rows = connection.execute(
            """SELECT c.id, c.slug, c.name, c.description, COUNT(p.id) AS product_count
            FROM categories c LEFT JOIN products p ON p.category_id = c.id AND p.active = 1
            GROUP BY c.id ORDER BY c.id"""
        ).fetchall()
        return [dict(row) for row in rows]


def list_products_page(
    db: Database, search: str = "", category: str = "", page: int = 1, page_size: int = 50
) -> tuple[list[dict], int]:
    clauses = ["p.active = 1"]
    params: list[object] = []
    if search.strip():
        clauses.append("(LOWER(p.name) LIKE ? OR LOWER(p.description) LIKE ?)")
        term = f"%{search.strip().lower()}%"
        params.extend([term, term])
    if category:
        clauses.append("c.slug = ?")
        params.append(category)
    where = " AND ".join(clauses)
    with db.read() as connection:
        total = connection.execute(
            f"""SELECT COUNT(*) FROM products p JOIN categories c ON c.id = p.category_id
            WHERE {where}""",
            params,
        ).fetchone()[0]
        rows = connection.execute(
            f"""SELECT p.id, p.slug, p.name, p.description, p.image_emoji, p.image_urls, p.accent,
            c.slug AS category_slug, c.name AS category_name,
            MIN(v.price_cents) AS min_price_cents, MAX(v.price_cents) AS max_price_cents,
            COALESCE(SUM(CASE WHEN v.stock > 0 AND v.active = 1 THEN 1 ELSE 0 END), 0) AS available_variants
            FROM products p JOIN categories c ON c.id = p.category_id
            LEFT JOIN variants v ON v.product_id = p.id
            WHERE {where} GROUP BY p.id ORDER BY p.id LIMIT ? OFFSET ?""",
            [*params, page_size, (page - 1) * page_size],
        ).fetchall()
    items = [
        {
            "id": row["id"], "slug": row["slug"], "name": row["name"], "description": row["description"],
            "image_emoji": row["image_emoji"], "image_urls": _images(row["image_urls"]), "accent": row["accent"],
            "category_slug": row["category_slug"], "category_name": row["category_name"],
            "min_price_cents": row["min_price_cents"], "max_price_cents": row["max_price_cents"],
            "available_variants": row["available_variants"],
        }
        for row in rows
    ]
    return items, total


def get_product(db: Database, slug: str) -> dict:
    with db.read() as connection:
        return _get_product_with_connection(connection, slug)


def _get_product_with_connection(connection: sqlite3.Connection, slug: str) -> dict:
    product = connection.execute(
        """SELECT p.*, c.slug AS category_slug, c.name AS category_name
        FROM products p JOIN categories c ON c.id = p.category_id
        WHERE p.slug = ? AND p.active = 1""",
        (slug,),
    ).fetchone()
    if product is None:
        raise ApiError(404, "Product not found")
    option_rows = connection.execute(
        "SELECT * FROM product_options WHERE product_id = ? ORDER BY id", (product["id"],)
    ).fetchall()
    value_rows = connection.execute(
        """SELECT ov.* FROM option_values ov JOIN product_options po ON po.id = ov.option_id
        WHERE po.product_id = ? ORDER BY ov.id""",
        (product["id"],),
    ).fetchall()
    values_by_option: dict[int, list[dict]] = {}
    for value in value_rows:
        values_by_option.setdefault(value["option_id"], []).append({"id": value["id"], "label": value["label"]})
    options = [
        {"id": option["id"], "name": option["name"], "values": values_by_option.get(option["id"], [])}
        for option in option_rows
    ]
    variant_rows = connection.execute(
        "SELECT * FROM variants WHERE product_id = ? AND active = 1 ORDER BY id", (product["id"],)
    ).fetchall()
    variant_value_rows = connection.execute(
        """SELECT viv.variant_id, ov.id FROM variant_option_values viv
        JOIN option_values ov ON ov.id = viv.option_value_id
        JOIN variants v ON v.id = viv.variant_id
        WHERE v.product_id = ? ORDER BY viv.variant_id, ov.id""",
        (product["id"],),
    ).fetchall()
    values_by_variant: dict[int, list[int]] = {}
    for value in variant_value_rows:
        values_by_variant.setdefault(value["variant_id"], []).append(value["id"])
    variants = [
        {
            "id": variant["id"], "sku": variant["sku"], "name": variant["name"],
            "price_cents": variant["price_cents"], "stock": variant["stock"],
            "stock_version": variant["stock_version"],
            "option_value_ids": values_by_variant.get(variant["id"], []),
        }
        for variant in variant_rows
    ]
    return {
        "id": product["id"], "slug": product["slug"], "name": product["name"], "description": product["description"],
        "image_emoji": product["image_emoji"], "image_urls": _images(product["image_urls"]), "accent": product["accent"],
        "category_slug": product["category_slug"], "category_name": product["category_name"],
        "options": options, "variants": variants,
    }
