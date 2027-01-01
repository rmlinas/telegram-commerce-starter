from contextlib import contextmanager
from datetime import datetime
import json
from pathlib import Path
import sqlite3

from .seed import CATEGORIES, PRODUCTS, SYNTHETIC_SLUGS


CURRENT_SCHEMA_VERSION = 3

SCHEMA = """
CREATE TABLE IF NOT EXISTS schema_meta (version INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    telegram_id INTEGER UNIQUE,
    demo_key TEXT UNIQUE,
    first_name TEXT NOT NULL,
    last_name TEXT,
    username TEXT,
    is_staff INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires_at INTEGER NOT NULL,
    created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS telegram_auth_replays (
    init_data_hash TEXT PRIMARY KEY,
    expires_at INTEGER NOT NULL,
    created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS categories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slug TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    description TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS products (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    category_id INTEGER NOT NULL REFERENCES categories(id),
    slug TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    description TEXT NOT NULL,
    image_emoji TEXT NOT NULL DEFAULT '',
    image_urls TEXT NOT NULL DEFAULT '[]',
    accent TEXT NOT NULL DEFAULT '#e2e8f0',
    active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS product_options (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
    name TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS option_values (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    option_id INTEGER NOT NULL REFERENCES product_options(id) ON DELETE CASCADE,
    label TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS variants (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
    sku TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    price_cents INTEGER NOT NULL CHECK(price_cents >= 0),
    stock INTEGER NOT NULL CHECK(stock >= 0),
    stock_version INTEGER NOT NULL DEFAULT 1,
    active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS variant_option_values (
    variant_id INTEGER NOT NULL REFERENCES variants(id) ON DELETE CASCADE,
    option_value_id INTEGER NOT NULL REFERENCES option_values(id) ON DELETE CASCADE,
    PRIMARY KEY (variant_id, option_value_id)
);
CREATE TABLE IF NOT EXISTS addresses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    full_name TEXT NOT NULL,
    street TEXT NOT NULL,
    city TEXT NOT NULL,
    postal_code TEXT NOT NULL,
    country TEXT NOT NULL DEFAULT '',
    phone TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS shipping_methods (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    description TEXT NOT NULL,
    price_cents INTEGER NOT NULL CHECK(price_cents >= 0),
    active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS cart_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    variant_id INTEGER NOT NULL REFERENCES variants(id) ON DELETE CASCADE,
    quantity INTEGER NOT NULL CHECK(quantity > 0),
    updated_at TEXT NOT NULL,
    UNIQUE(user_id, variant_id)
);
CREATE TABLE IF NOT EXISTS checkout_quotes (
    id TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    address_snapshot TEXT NOT NULL,
    shipping_method_id INTEGER NOT NULL REFERENCES shipping_methods(id),
    shipping_method_name TEXT NOT NULL,
    items_snapshot TEXT NOT NULL,
    subtotal_cents INTEGER NOT NULL,
    shipping_cents INTEGER NOT NULL,
    total_cents INTEGER NOT NULL,
    currency TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open',
    created_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL,
    version INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    status TEXT NOT NULL,
    subtotal_cents INTEGER NOT NULL,
    shipping_cents INTEGER NOT NULL,
    total_cents INTEGER NOT NULL,
    idempotency_key TEXT NOT NULL,
    request_hash TEXT NOT NULL,
    address_id INTEGER REFERENCES addresses(id),
    delivery_snapshot TEXT NOT NULL DEFAULT '{}',
    delivery_review_required INTEGER NOT NULL DEFAULT 0,
    shipping_method_id INTEGER REFERENCES shipping_methods(id),
    shipping_method_name TEXT NOT NULL DEFAULT '',
    currency TEXT NOT NULL DEFAULT 'USD',
    quote_id TEXT,
    quote_version INTEGER,
    expires_at INTEGER,
    reservation_released_at INTEGER,
    stock_state TEXT NOT NULL DEFAULT 'reserved',
    paid_at INTEGER,
    cancelled_at INTEGER,
    cancel_reason TEXT,
    created_at TEXT NOT NULL,
    UNIQUE(user_id, idempotency_key)
);
CREATE TABLE IF NOT EXISTS order_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
    variant_id INTEGER NOT NULL REFERENCES variants(id),
    product_id INTEGER REFERENCES products(id),
    sku TEXT NOT NULL DEFAULT '',
    product_slug TEXT NOT NULL DEFAULT '',
    option_snapshot TEXT NOT NULL DEFAULT '[]',
    product_name TEXT NOT NULL,
    variant_name TEXT NOT NULL,
    quantity INTEGER NOT NULL CHECK(quantity > 0),
    unit_price_cents INTEGER NOT NULL CHECK(unit_price_cents >= 0)
);
CREATE TABLE IF NOT EXISTS order_status_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
    from_status TEXT,
    to_status TEXT NOT NULL,
    reason TEXT,
    actor_user_id INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS payments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER NOT NULL UNIQUE REFERENCES orders(id) ON DELETE CASCADE,
    provider TEXT NOT NULL,
    external_id TEXT NOT NULL UNIQUE,
    event_id TEXT,
    status TEXT NOT NULL,
    amount_cents INTEGER NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS inventory_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    variant_id INTEGER NOT NULL REFERENCES variants(id) ON DELETE CASCADE,
    delta INTEGER NOT NULL,
    reason TEXT NOT NULL,
    adjustment_id TEXT,
    request_hash TEXT,
    stock_version INTEGER,
    available_after INTEGER,
    reserved_after INTEGER,
    actor_user_id INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL
);
"""


INDEXES = """
CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id);
CREATE INDEX IF NOT EXISTS idx_cart_user ON cart_items(user_id);
CREATE INDEX IF NOT EXISTS idx_orders_user ON orders(user_id);
CREATE INDEX IF NOT EXISTS idx_orders_status ON orders(status, expires_at);
CREATE INDEX IF NOT EXISTS idx_order_items_order ON order_items(order_id);
CREATE INDEX IF NOT EXISTS idx_quote_user ON checkout_quotes(user_id, status);
CREATE INDEX IF NOT EXISTS idx_history_order ON order_status_history(order_id);
CREATE INDEX IF NOT EXISTS idx_inventory_variant ON inventory_events(variant_id);
CREATE UNIQUE INDEX IF NOT EXISTS idx_payments_event ON payments(event_id) WHERE event_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS idx_inventory_adjustment ON inventory_events(adjustment_id) WHERE adjustment_id IS NOT NULL;
"""


COLUMN_MIGRATIONS = {
    "users": {"is_staff": "INTEGER NOT NULL DEFAULT 0"},
    "products": {
        "image_emoji": "TEXT NOT NULL DEFAULT ''",
        "image_urls": "TEXT NOT NULL DEFAULT '[]'",
        "accent": "TEXT NOT NULL DEFAULT '#e2e8f0'",
    },
    "variants": {
        "active": "INTEGER NOT NULL DEFAULT 1",
        "stock_version": "INTEGER NOT NULL DEFAULT 1",
    },
    "addresses": {"country": "TEXT NOT NULL DEFAULT ''"},
    "orders": {
        "address_id": "INTEGER REFERENCES addresses(id)",
        "delivery_snapshot": "TEXT NOT NULL DEFAULT '{}'",
        "delivery_review_required": "INTEGER NOT NULL DEFAULT 0",
        "shipping_method_id": "INTEGER REFERENCES shipping_methods(id)",
        "shipping_method_name": "TEXT NOT NULL DEFAULT ''",
        "currency": "TEXT NOT NULL DEFAULT 'USD'",
        "quote_id": "TEXT",
        "quote_version": "INTEGER",
        "expires_at": "INTEGER",
        "reservation_released_at": "INTEGER",
        "stock_state": "TEXT NOT NULL DEFAULT 'reserved'",
        "paid_at": "INTEGER",
        "cancelled_at": "INTEGER",
        "cancel_reason": "TEXT",
    },
    "order_items": {
        "product_id": "INTEGER REFERENCES products(id)",
        "sku": "TEXT NOT NULL DEFAULT ''",
        "product_slug": "TEXT NOT NULL DEFAULT ''",
        "option_snapshot": "TEXT NOT NULL DEFAULT '[]'",
    },
    "payments": {"event_id": "TEXT"},
    "inventory_events": {
        "adjustment_id": "TEXT",
        "request_hash": "TEXT",
        "stock_version": "INTEGER",
        "available_after": "INTEGER",
        "reserved_after": "INTEGER",
    },
}


def reserved_stock(connection: sqlite3.Connection, variant_id: int) -> int:
    return connection.execute(
        """SELECT COALESCE(SUM(oi.quantity), 0) FROM order_items oi
        JOIN orders o ON o.id = oi.order_id
        WHERE oi.variant_id = ? AND o.status = 'pending_payment' AND o.stock_state = 'reserved'""",
        (variant_id,),
    ).fetchone()[0]


class Database:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 10000")
        return connection

    @contextmanager
    def read(self):
        connection = self.connect()
        try:
            yield connection
        finally:
            connection.close()

    @contextmanager
    def write(self, immediate: bool = False):
        connection = self.connect()
        try:
            connection.execute("BEGIN IMMEDIATE" if immediate else "BEGIN")
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def initialize(self, provision_demo: bool = True) -> None:
        connection = self.connect()
        try:
            self._guard_schema_version(connection)
            connection.execute("PRAGMA journal_mode = WAL")
            connection.executescript(SCHEMA)
            connection.execute("BEGIN IMMEDIATE")
            self._migrate(connection)
            if provision_demo and connection.execute("SELECT COUNT(*) FROM products").fetchone()[0] == 0:
                self._seed(connection)
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def _guard_schema_version(self, connection: sqlite3.Connection) -> int:
        table = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'schema_meta'"
        ).fetchone()
        if table is None:
            return 1
        rows = connection.execute("SELECT version FROM schema_meta").fetchall()
        if len(rows) > 1:
            raise RuntimeError("Invalid schema version metadata")
        version = rows[0][0] if rows else 1
        if type(version) is not int or not 1 <= version <= CURRENT_SCHEMA_VERSION:
            raise RuntimeError(f"Unsupported schema version {version}")
        return version

    def _migrate(self, connection: sqlite3.Connection) -> None:
        self._guard_schema_version(connection)
        for table, columns in COLUMN_MIGRATIONS.items():
            existing = {row["name"] for row in connection.execute(f"PRAGMA table_info({table})")}
            for name, definition in columns.items():
                if name not in existing:
                    connection.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")
        for statement in INDEXES.split(";"):
            if statement.strip():
                connection.execute(statement)
        orders = connection.execute("SELECT id, delivery_snapshot FROM orders").fetchall()
        for order in orders:
            try:
                delivery = json.loads(order["delivery_snapshot"] or "{}")
            except (TypeError, json.JSONDecodeError):
                delivery = {}
            required = ("full_name", "street", "city", "postal_code", "country")
            review_required = not isinstance(delivery, dict) or any(
                not isinstance(delivery.get(field), str) or not delivery[field].strip() for field in required
            )
            connection.execute(
                "UPDATE orders SET delivery_review_required = ? WHERE id = ?",
                (int(review_required), order["id"]),
            )
        connection.execute(
            "UPDATE orders SET stock_state = 'consumed' WHERE status IN ('paid', 'fulfilled', 'dispatched', 'completed')"
        )
        connection.execute(
            "UPDATE orders SET stock_state = 'released' WHERE status IN ('cancelled', 'expired')"
        )
        pending = connection.execute(
            "SELECT id, created_at FROM orders WHERE status = 'pending_payment' AND expires_at IS NULL"
        ).fetchall()
        for order in pending:
            try:
                created_at = int(datetime.fromisoformat(order["created_at"]).timestamp())
            except (ValueError, TypeError):
                created_at = 0
            connection.execute(
                "UPDATE orders SET expires_at = ? WHERE id = ?", (created_at + 900, order["id"])
            )
        if connection.execute("SELECT COUNT(*) FROM schema_meta").fetchone()[0] == 0:
            connection.execute("INSERT INTO schema_meta (version) VALUES (?)", (CURRENT_SCHEMA_VERSION,))
        else:
            connection.execute("UPDATE schema_meta SET version = ?", (CURRENT_SCHEMA_VERSION,))

    def validate_production(self, settings) -> None:
        if settings.app_env != "production":
            return
        with self.read() as connection:
            demo_user = connection.execute("SELECT 1 FROM users WHERE demo_key IS NOT NULL LIMIT 1").fetchone()
            placeholders = ",".join("?" for _ in SYNTHETIC_SLUGS)
            demo_product = connection.execute(
                f"SELECT 1 FROM products WHERE slug IN ({placeholders}) LIMIT 1", tuple(SYNTHETIC_SLUGS)
            ).fetchone()
        if demo_user or demo_product:
            raise RuntimeError("Production database contains demo data; use a separate production database")

    def backup(self, destination: str | Path) -> None:
        target = Path(destination)
        target.parent.mkdir(parents=True, exist_ok=True)
        source = self.connect()
        destination_connection = sqlite3.connect(target)
        try:
            source.backup(destination_connection)
        finally:
            destination_connection.close()
            source.close()

    def restore(self, source: str | Path) -> None:
        source_connection = sqlite3.connect(source)
        target = self.connect()
        try:
            source_connection.backup(target)
        finally:
            target.close()
            source_connection.close()

    def _seed(self, connection: sqlite3.Connection) -> None:
        for slug, name, description in CATEGORIES:
            connection.execute("INSERT INTO categories (slug, name, description) VALUES (?, ?, ?)", (slug, name, description))
        for name, description, price in [
            ("Standard delivery", "Tracked delivery in 3–5 business days", 499),
            ("Express delivery", "Priority delivery in 1–2 business days", 999),
        ]:
            connection.execute(
                "INSERT INTO shipping_methods (name, description, price_cents) VALUES (?, ?, ?)",
                (name, description, price),
            )
        for product in PRODUCTS:
            category_id = connection.execute("SELECT id FROM categories WHERE slug = ?", (product["category"],)).fetchone()[0]
            image_urls = json.dumps([
                f"/assets/products/{product['slug']}.svg",
                f"/assets/products/{product['slug']}-detail.svg",
            ])
            product_id = connection.execute(
                """INSERT INTO products
                (category_id, slug, name, description, image_emoji, image_urls, accent)
                VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (category_id, product["slug"], product["name"], product["description"], product["emoji"], image_urls, product["accent"]),
            ).lastrowid
            value_ids = {}
            for option_name, labels in product["options"]:
                option_id = connection.execute(
                    "INSERT INTO product_options (product_id, name) VALUES (?, ?)", (product_id, option_name)
                ).lastrowid
                for label in labels:
                    value_ids[(option_name, label)] = connection.execute(
                        "INSERT INTO option_values (option_id, label) VALUES (?, ?)", (option_id, label)
                    ).lastrowid
            for variant_name, sku, price, stock, selected in product["variants"]:
                variant_id = connection.execute(
                    """INSERT INTO variants (product_id, sku, name, price_cents, stock)
                    VALUES (?, ?, ?, ?, ?)""",
                    (product_id, sku, variant_name, price, stock),
                ).lastrowid
                for key, label in selected.items():
                    connection.execute(
                        "INSERT INTO variant_option_values (variant_id, option_value_id) VALUES (?, ?)",
                        (variant_id, value_ids[(key, label)]),
                    )
