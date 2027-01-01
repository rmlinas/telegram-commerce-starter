import sqlite3

from app.db import Database
from app.checkout import expire_pending_orders


def test_legacy_schema_migrates_and_backup_restores(tmp_path):
    legacy_path = tmp_path / "legacy.sqlite3"
    connection = sqlite3.connect(legacy_path)
    connection.executescript(
        """
        CREATE TABLE users (
            id INTEGER PRIMARY KEY AUTOINCREMENT, telegram_id INTEGER UNIQUE, demo_key TEXT UNIQUE,
            first_name TEXT NOT NULL, last_name TEXT, username TEXT, created_at TEXT NOT NULL
        );
        CREATE TABLE orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, status TEXT NOT NULL,
            subtotal_cents INTEGER NOT NULL, shipping_cents INTEGER NOT NULL, total_cents INTEGER NOT NULL,
            idempotency_key TEXT NOT NULL, request_hash TEXT NOT NULL, created_at TEXT NOT NULL,
            UNIQUE(user_id, idempotency_key)
        );
        CREATE TABLE order_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT, order_id INTEGER NOT NULL, variant_id INTEGER NOT NULL,
            product_name TEXT NOT NULL, variant_name TEXT NOT NULL, quantity INTEGER NOT NULL,
            unit_price_cents INTEGER NOT NULL
        );
        """
    )
    connection.close()
    database = Database(legacy_path)
    database.initialize(provision_demo=False)
    with database.read() as migrated:
        order_columns = {row["name"] for row in migrated.execute("PRAGMA table_info(orders)")}
        user_columns = {row["name"] for row in migrated.execute("PRAGMA table_info(users)")}
        item_columns = {row["name"] for row in migrated.execute("PRAGMA table_info(order_items)")}
        assert "delivery_snapshot" in order_columns and "expires_at" in order_columns
        assert "is_staff" in user_columns and "sku" in item_columns
        assert migrated.execute("SELECT version FROM schema_meta").fetchone()[0] == 3
    backup_path = tmp_path / "backup.sqlite3"
    database.backup(backup_path)
    restored_path = tmp_path / "restored.sqlite3"
    restored = Database(restored_path)
    restored.restore(backup_path)
    with restored.read() as connection:
        assert connection.execute("SELECT version FROM schema_meta").fetchone()[0] == 3
        assert connection.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 0


def test_legacy_pending_order_gets_a_bounded_reservation_and_delivery_review_flag(tmp_path):
    path = tmp_path / "legacy-pending.sqlite3"
    connection = sqlite3.connect(path)
    connection.executescript(
        """
        CREATE TABLE users (
            id INTEGER PRIMARY KEY AUTOINCREMENT, telegram_id INTEGER UNIQUE, demo_key TEXT UNIQUE,
            first_name TEXT NOT NULL, last_name TEXT, username TEXT, created_at TEXT NOT NULL
        );
        CREATE TABLE orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, status TEXT NOT NULL,
            subtotal_cents INTEGER NOT NULL, shipping_cents INTEGER NOT NULL, total_cents INTEGER NOT NULL,
            idempotency_key TEXT NOT NULL, request_hash TEXT NOT NULL, created_at TEXT NOT NULL,
            UNIQUE(user_id, idempotency_key)
        );
        INSERT INTO users (telegram_id, first_name, created_at) VALUES (1, 'Legacy', '2020-01-01T00:00:00+00:00');
        INSERT INTO orders (
            user_id, status, subtotal_cents, shipping_cents, total_cents,
            idempotency_key, request_hash, created_at
        ) VALUES (1, 'pending_payment', 100, 0, 100, 'legacy-key', 'legacy-hash', '2020-01-01T00:00:00+00:00');
        """
    )
    connection.close()
    database = Database(path)
    database.initialize(provision_demo=False)
    with database.read() as migrated:
        order = migrated.execute("SELECT * FROM orders").fetchone()
        assert order["expires_at"] is not None and order["expires_at"] < 2_000_000_000
        assert order["delivery_snapshot"] == '{}'
        assert order["delivery_review_required"] == 1
    assert expire_pending_orders(database) == 1
    with database.read() as expired:
        assert expired.execute("SELECT status FROM orders").fetchone()[0] == "expired"
        assert expired.execute("SELECT reservation_released_at FROM orders").fetchone()[0] is not None
