from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import replace
import sqlite3

import pytest
from fastapi.testclient import TestClient

from app import checkout
from app.config import Settings
from app.db import Database
from app.errors import ApiError
from app.main import create_app
from conftest import add_variant, create_quote, headers, login, place_quote_order
from test_auth import make_init_data


def selected_variant(client, sku="CLOUD-SAND-A5"):
    product = client.get("/api/products/cloud-notebook").json()
    return next(variant for variant in product["variants"] if variant["sku"] == sku)


def merchant_product(client, token, slug="cloud-notebook"):
    response = client.get("/api/merchant/products", headers=headers(token), params={"search": slug})
    assert response.status_code == 200, response.text
    return next(product for product in response.json() if product["slug"] == slug)


def product_update_payload(product):
    return {
        "category_id": product["category_id"],
        "slug": product["slug"],
        "name": product["name"],
        "description": product["description"],
        "image_urls": product["image_urls"],
        "active": product["active"],
        "options": deepcopy(product["options"]),
        "variants": [
            {
                "id": variant["id"],
                "sku": variant["sku"],
                "name": variant["name"],
                "price_cents": variant["price_cents"],
                "stock": variant["stock"],
                "option_value_ids": variant["option_value_ids"],
                "option_selections": {},
            }
            for variant in product["variants"]
        ],
    }


def create_simple_product(client, token, slug, stock=12, sku=None):
    payload = {
        "category_id": 1,
        "slug": slug,
        "name": slug,
        "description": "Synthetic regression product",
        "image_urls": [],
        "active": True,
        "options": [],
        "variants": [
            {
                "sku": sku or slug.upper(),
                "name": "Standard",
                "price_cents": 1000,
                "stock": stock,
                "option_value_ids": [],
                "option_selections": {},
            }
        ],
    }
    response = client.post("/api/merchant/products", headers=headers(token), json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def order_for_variant(client, token, variant, key):
    add_variant(client, token, variant["id"])
    quote = create_quote(client, token)
    response = place_quote_order(client, token, quote, key)
    assert response.status_code == 200, response.text
    return quote, response.json()


def test_staff_revocation_applies_to_existing_session_after_restart(tmp_path):
    settings = Settings(
        app_env="production",
        telegram_bot_token="test-bot-token",
        database_path=str(tmp_path / "production.sqlite3"),
        payment_mode="none",
        seed_demo_data=False,
        merchant_telegram_ids=(100,),
    )
    identity = {"id": 100, "first_name": "Staff", "username": "staff"}
    with TestClient(create_app(settings)) as first:
        auth = first.post("/api/auth/telegram", json={"init_data": make_init_data(user=identity)})
        assert auth.status_code == 200, auth.text
        token = auth.json()["session_token"]
        assert first.get("/api/merchant/overview", headers=headers(token)).status_code == 200
    revoked = replace(settings, merchant_telegram_ids=())
    with TestClient(create_app(revoked)) as restarted:
        me = restarted.get("/api/auth/me", headers=headers(token))
        assert me.status_code == 200
        assert me.json()["user"]["is_staff"] is False
        assert restarted.get("/api/merchant/overview", headers=headers(token)).status_code == 403
        mutation = restarted.post(
            "/api/merchant/categories",
            headers=headers(token),
            json={"slug": "revoked", "name": "Revoked", "description": "Must not be written"},
        )
        assert mutation.status_code == 403
    with sqlite3.connect(settings.database_path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM categories").fetchone()[0] == 0


def test_production_manual_payment_requires_configured_merchants(tmp_path):
    settings = Settings(
        app_env="production",
        telegram_bot_token="test-bot-token",
        database_path=str(tmp_path / "manual.sqlite3"),
        payment_mode="manual",
        seed_demo_data=False,
        merchant_telegram_ids=(),
    )
    with pytest.raises(ValueError, match="MERCHANT_TELEGRAM_IDS"):
        create_app(settings)


@pytest.mark.parametrize("material", ["sku", "product_name", "product_slug", "variant_name", "option_label"])
def test_material_quote_identity_change_requires_new_review(client, material):
    buyer = login(client, "alice")
    merchant = login(client, "merchant")
    selected = selected_variant(client)
    add_variant(client, buyer, selected["id"])
    quote = create_quote(client, buyer)
    product = merchant_product(client, merchant)
    payload = product_update_payload(product)
    target = next(variant for variant in payload["variants"] if variant["id"] == selected["id"])
    if material == "sku":
        target["sku"] = "CLOUD-SAND-A5-NEW"
    elif material == "product_name":
        payload["name"] = "Materially renamed notebook"
    elif material == "product_slug":
        payload["slug"] = "cloud-notebook-new"
    elif material == "variant_name":
        target["name"] = "Materially renamed variant"
    else:
        payload["options"][0]["values"][0]["label"] = "Changed option label"
    updated = client.put(f"/api/merchant/products/{product['id']}", headers=headers(merchant), json=payload)
    assert updated.status_code == 200, updated.text
    response = place_quote_order(client, buyer, quote, f"material-{material}-01")
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "quote_conflict"
    refreshed = response.json()["quote"]
    refreshed_item = next(item for item in refreshed["items"] if item["variant_id"] == selected["id"])
    assert refreshed_item["product_slug"] == payload["slug"]
    assert refreshed_item["product_name"] == payload["name"]
    assert refreshed_item["variant_name"] == target["name"]
    assert refreshed_item["sku"] == target["sku"]
    assert refreshed_item["options"]
    confirmed = place_quote_order(client, buyer, refreshed, f"material-{material}-02")
    assert confirmed.status_code == 200, confirmed.text


def test_quote_currency_change_requires_new_review(client, app, settings):
    buyer = login(client)
    selected = selected_variant(client)
    add_variant(client, buyer, selected["id"])
    quote = create_quote(client, buyer)
    app.state.settings = replace(settings, store_currency="EUR")
    response = place_quote_order(client, buyer, quote, "currency-change-01")
    assert response.status_code == 409
    assert response.json()["quote"]["currency"] == "EUR"


def test_pending_reservation_locks_variant_identity(client, settings):
    buyer = login(client, "alice")
    merchant = login(client, "merchant")
    selected = selected_variant(client)
    _, order = order_for_variant(client, buyer, selected, "identity-lock-0001")
    assert order["status"] == "pending_payment"
    product = merchant_product(client, merchant)
    payload = product_update_payload(product)
    target = next(variant for variant in payload["variants"] if variant["id"] == selected["id"])
    target["sku"] = "REPURPOSED-SKU"
    response = client.put(f"/api/merchant/products/{product['id']}", headers=headers(merchant), json=payload)
    assert response.status_code == 409
    assert response.json()["code"] == "reservation_identity_locked"
    with sqlite3.connect(settings.database_path) as connection:
        assert connection.execute("SELECT sku FROM variants WHERE id = ?", (selected["id"],)).fetchone()[0] == selected["sku"]


def test_stock_version_prevents_stale_absolute_overwrite_and_delta_replay(client, settings):
    buyer = login(client, "alice")
    merchant = login(client, "merchant")
    product = create_simple_product(client, merchant, "stock-regression", stock=12)
    variant = product["variants"][0]
    assert variant["stock_version"] == 1
    _, order = order_for_variant(client, buyer, variant, "stock-regression-order")
    current = merchant_product(client, merchant, "stock-regression")["variants"][0]
    assert current["stock"] == 11
    assert current["reserved_stock"] == 1
    assert current["physical_stock"] == 12
    assert current["stock_version"] == 2
    stale = client.patch(
        f"/api/merchant/variants/{variant['id']}",
        headers=headers(merchant),
        json={"stock": 12, "expected_stock_version": 1, "adjustment_id": "stale-absolute-01"},
    )
    assert stale.status_code == 409
    assert stale.json()["code"] == "stock_conflict"
    adjustment = {"stock_delta": 2, "expected_stock_version": 2, "adjustment_id": "delta-replay-0001"}
    first = client.patch(f"/api/merchant/variants/{variant['id']}", headers=headers(merchant), json=adjustment)
    assert first.status_code == 200, first.text
    assert first.json()["stock"] == 13
    assert first.json()["reserved_stock"] == 1
    assert first.json()["physical_stock"] == 14
    assert first.json()["stock_version"] == 3
    replay = client.patch(f"/api/merchant/variants/{variant['id']}", headers=headers(merchant), json=adjustment)
    assert replay.status_code == 200, replay.text
    assert replay.json()["stock"] == 13
    reused = client.patch(
        f"/api/merchant/variants/{variant['id']}", headers=headers(merchant), json=dict(adjustment, stock_delta=3)
    )
    assert reused.status_code == 409
    assert reused.json()["code"] == "adjustment_conflict"
    with sqlite3.connect(settings.database_path) as connection:
        assert connection.execute("SELECT stock FROM variants WHERE id = ?", (variant["id"],)).fetchone()[0] == 13
        events = connection.execute(
            "SELECT actor_user_id FROM inventory_events WHERE adjustment_id = 'delta-replay-0001'"
        ).fetchall()
        assert len(events) == 1
        merchant_id = connection.execute("SELECT id FROM users WHERE demo_key = 'demo-merchant'").fetchone()[0]
        assert events[0][0] == merchant_id
        assert connection.execute("SELECT status FROM orders WHERE id = ?", (order["id"],)).fetchone()[0] == "pending_payment"


def test_expiry_release_and_paid_consumption_keep_inventory_accounting(client, settings):
    for outcome in ("paid", "expired"):
        buyer = login(client, "alice" if outcome == "paid" else "bob")
        merchant = login(client, "merchant")
        slug = f"accounting-{outcome}"
        product = create_simple_product(client, merchant, slug, stock=5)
        variant = product["variants"][0]
        _, order = order_for_variant(client, buyer, variant, f"accounting-{outcome}-order")
        if outcome == "paid":
            response = client.post(
                "/api/payments/simulator/confirm",
                headers=headers(buyer),
                json={"order_id": order["id"], "outcome": "succeeded"},
            )
            assert response.status_code == 200
        else:
            with sqlite3.connect(settings.database_path) as connection:
                connection.execute("UPDATE orders SET expires_at = 0 WHERE id = ?", (order["id"],))
            assert client.get(f"/api/orders/{order['id']}", headers=headers(buyer)).json()["status"] == "expired"
        current = next(
            item for item in merchant_product(client, merchant, slug)["variants"] if item["id"] == variant["id"]
        )
        assert current["reserved_stock"] == 0
        assert current["stock"] == (4 if outcome == "paid" else 5)
        assert current["physical_stock"] == current["stock"]
        assert current["stock_version"] == (2 if outcome == "paid" else 3)


@pytest.mark.parametrize("offset", [-1, 0, 1])
def test_payment_deadline_is_atomic_at_before_equal_and_after(client, settings, monkeypatch, offset):
    token = login(client)
    selected = selected_variant(client)
    _, order = order_for_variant(client, token, selected, f"deadline-{offset}-0001")
    monkeypatch.setattr(checkout, "expire_pending_orders", lambda db: 0)
    monkeypatch.setattr(checkout, "_now", lambda: order["expires_at"] + offset)
    response = client.post(
        "/api/payments/simulator/confirm",
        headers=headers(token),
        json={"order_id": order["id"], "outcome": "succeeded"},
    )
    if offset < 0:
        assert response.status_code == 200, response.text
        assert response.json()["status"] == "paid"
    else:
        assert response.status_code == 409, response.text
        assert response.json()["code"] == "order_expired"
    with sqlite3.connect(settings.database_path) as connection:
        status = connection.execute("SELECT status FROM orders WHERE id = ?", (order["id"],)).fetchone()[0]
        stock = connection.execute("SELECT stock FROM variants WHERE id = ?", (selected["id"],)).fetchone()[0]
        releases = connection.execute(
            "SELECT COUNT(*) FROM inventory_events WHERE reason = 'reservation_released'"
        ).fetchone()[0]
        assert status == ("paid" if offset < 0 else "expired")
        assert stock == (selected["stock"] - 1 if offset < 0 else selected["stock"])
        assert releases == (0 if offset < 0 else 1)


@pytest.mark.parametrize("offset", [-1, 0])
def test_payment_and_expiry_workers_are_race_safe(settings, monkeypatch, offset):
    app = create_app(settings)
    with TestClient(app) as first, TestClient(app) as second:
        token = login(first)
        selected = selected_variant(first)
        _, order = order_for_variant(first, token, selected, f"payment-race-{offset}-0001")
        monkeypatch.setattr(checkout, "_now", lambda: order["expires_at"] + offset)
        with ThreadPoolExecutor(max_workers=2) as executor:
            payment_future = executor.submit(
                second.post,
                "/api/payments/simulator/confirm",
                headers=headers(token),
                json={"order_id": order["id"], "outcome": "succeeded"},
            )
            expiry_future = executor.submit(checkout.expire_pending_orders, app.state.db)
            payment = payment_future.result()
            expiry_future.result()
        with sqlite3.connect(settings.database_path) as connection:
            status = connection.execute("SELECT status FROM orders WHERE id = ?", (order["id"],)).fetchone()[0]
            stock = connection.execute("SELECT stock FROM variants WHERE id = ?", (selected["id"],)).fetchone()[0]
            releases = connection.execute(
                "SELECT COUNT(*) FROM inventory_events WHERE reason = 'reservation_released'"
            ).fetchone()[0]
            assert status == ("paid" if offset < 0 else "expired")
            assert payment.status_code == (200 if offset < 0 else 409)
            assert stock == (selected["stock"] - 1 if offset < 0 else selected["stock"])
            assert releases == (0 if offset < 0 else 1)


def test_cancel_and_expiry_workers_release_exactly_once(settings, monkeypatch):
    app = create_app(settings)
    with TestClient(app) as first, TestClient(app) as second:
        token = login(first)
        selected = selected_variant(first)
        _, order = order_for_variant(first, token, selected, "cancel-race-000001")
        monkeypatch.setattr(checkout, "_now", lambda: order["expires_at"] + 1)
        with ThreadPoolExecutor(max_workers=2) as executor:
            cancel_future = executor.submit(second.post, f"/api/orders/{order['id']}/cancel", headers=headers(token))
            expiry_future = executor.submit(checkout.expire_pending_orders, app.state.db)
            cancel = cancel_future.result()
            expiry_future.result()
        assert cancel.status_code == 409
        with sqlite3.connect(settings.database_path) as connection:
            assert connection.execute("SELECT status FROM orders WHERE id = ?", (order["id"],)).fetchone()[0] == "expired"
            assert connection.execute("SELECT stock FROM variants WHERE id = ?", (selected["id"],)).fetchone()[0] == selected["stock"]
            assert connection.execute(
                "SELECT COUNT(*) FROM inventory_events WHERE reason = 'reservation_released'"
            ).fetchone()[0] == 1


def test_late_payment_is_rejected_after_restart(settings, monkeypatch):
    with TestClient(create_app(settings)) as first:
        token = login(first)
        selected = selected_variant(first)
        _, order = order_for_variant(first, token, selected, "restart-late-000001")
    monkeypatch.setattr(checkout, "_now", lambda: order["expires_at"])
    with TestClient(create_app(settings)) as restarted:
        response = restarted.post(
            "/api/payments/simulator/confirm",
            headers=headers(token),
            json={"order_id": order["id"], "outcome": "succeeded"},
        )
        assert response.status_code == 409
        assert response.json()["code"] == "order_expired"
    with sqlite3.connect(settings.database_path) as connection:
        assert connection.execute("SELECT status FROM orders WHERE id = ?", (order["id"],)).fetchone()[0] == "expired"
        assert connection.execute("SELECT stock FROM variants WHERE id = ?", (selected["id"],)).fetchone()[0] == selected["stock"]
        assert connection.execute(
            "SELECT COUNT(*) FROM inventory_events WHERE reason = 'reservation_released'"
        ).fetchone()[0] == 1


def test_duplicate_option_combinations_and_ambiguous_selections_are_rejected(client):
    merchant = login(client, "merchant")
    payload = {
        "category_id": 1,
        "slug": "duplicate-options",
        "name": "Duplicate options",
        "description": "Synthetic duplicate option test",
        "image_urls": [],
        "active": True,
        "options": [{"name": "Color", "values": [{"label": "Red"}, {"label": "Blue"}]}],
        "variants": [
            {"sku": "DUP-RED-1", "name": "One", "price_cents": 1000, "stock": 1, "option_value_ids": [], "option_selections": {"Color": "Red"}},
            {"sku": "DUP-RED-2", "name": "Two", "price_cents": 1000, "stock": 1, "option_value_ids": [], "option_selections": {"Color": "Red"}},
        ],
    }
    duplicate = client.post("/api/merchant/products", headers=headers(merchant), json=payload)
    assert duplicate.status_code == 409
    assert duplicate.json()["code"] == "duplicate_variant_options"
    payload["variants"][1]["option_selections"] = {"Color": "Blue"}
    created = client.post("/api/merchant/products", headers=headers(merchant), json=payload)
    assert created.status_code == 201, created.text
    product = created.json()
    update = product_update_payload(product)
    update["variants"][0]["option_selections"] = {"Color": "Red"}
    ambiguous = client.put(f"/api/merchant/products/{product['id']}", headers=headers(merchant), json=update)
    assert ambiguous.status_code == 422
    assert ambiguous.json()["code"] == "validation_error"


def test_product_update_uniqueness_error_is_typed_conflict(client):
    merchant = login(client, "merchant")
    first = create_simple_product(client, merchant, "unique-first", sku="UNIQUE-SHARED")
    second = create_simple_product(client, merchant, "unique-second", sku="UNIQUE-SECOND")
    payload = product_update_payload(second)
    payload["variants"][0]["sku"] = first["variants"][0]["sku"]
    response = client.put(f"/api/merchant/products/{second['id']}", headers=headers(merchant), json=payload)
    assert response.status_code == 409
    assert response.json()["code"] == "duplicate_resource"


def test_future_schema_version_is_refused(tmp_path):
    path = tmp_path / "future.sqlite3"
    database = Database(path)
    database.initialize(provision_demo=False)
    with database.write(immediate=True) as connection:
        connection.execute("UPDATE schema_meta SET version = 99")
    with pytest.raises(RuntimeError, match="schema version"):
        Database(path).initialize(provision_demo=False)
    with sqlite3.connect(path) as connection:
        assert connection.execute("SELECT version FROM schema_meta").fetchone()[0] == 99


def test_legacy_blank_delivery_requires_manual_review(tmp_path):
    path = tmp_path / "legacy-delivery.sqlite3"
    connection = sqlite3.connect(path)
    connection.executescript(
        """
        CREATE TABLE schema_meta (version INTEGER NOT NULL);
        INSERT INTO schema_meta (version) VALUES (2);
        CREATE TABLE users (
            id INTEGER PRIMARY KEY AUTOINCREMENT, telegram_id INTEGER UNIQUE, demo_key TEXT UNIQUE,
            first_name TEXT NOT NULL, last_name TEXT, username TEXT, is_staff INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );
        CREATE TABLE orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, status TEXT NOT NULL,
            subtotal_cents INTEGER NOT NULL, shipping_cents INTEGER NOT NULL, total_cents INTEGER NOT NULL,
            idempotency_key TEXT NOT NULL, request_hash TEXT NOT NULL, created_at TEXT NOT NULL,
            delivery_snapshot TEXT NOT NULL DEFAULT '{}', stock_state TEXT NOT NULL DEFAULT 'consumed',
            UNIQUE(user_id, idempotency_key)
        );
        INSERT INTO users (telegram_id, first_name, created_at) VALUES (1, 'Legacy', '2020-01-01T00:00:00+00:00');
        INSERT INTO orders (
            user_id, status, subtotal_cents, shipping_cents, total_cents,
            idempotency_key, request_hash, created_at
        ) VALUES (1, 'paid', 100, 0, 100, 'legacy-paid-key', 'legacy-hash', '2020-01-01T00:00:00+00:00');
        """
    )
    connection.close()
    database = Database(path)
    database.initialize(provision_demo=False)
    with database.read() as migrated:
        order = migrated.execute("SELECT * FROM orders").fetchone()
        assert order["delivery_review_required"] == 1
        assert migrated.execute("SELECT version FROM schema_meta").fetchone()[0] == 3
    with pytest.raises(ApiError) as error:
        checkout.transition_order(database, order["id"], "fulfilled", "test", 1)
    assert error.value.status_code == 409
    assert error.value.code == "delivery_review_required"


def test_pagination_exposes_51_plus_products_and_filtered_orders(client):
    buyer = login(client, "alice")
    merchant = login(client, "merchant")
    for index in range(51):
        create_simple_product(client, merchant, f"pagination-product-{index:02d}", stock=1)
    for path, params in (
        ("/api/products", {"search": "pagination-product"}),
        ("/api/merchant/products", {"search": "pagination-product"}),
    ):
        request_headers = headers(merchant) if "merchant" in path else {}
        first = client.get(path, headers=request_headers, params={**params, "page": 1, "page_size": 50})
        second = client.get(path, headers=request_headers, params={**params, "page": 2, "page_size": 50})
        assert first.status_code == 200 and second.status_code == 200
        assert first.headers["X-Total-Count"] == "51"
        assert len(first.json()) == 50
        assert len(second.json()) == 1
    product = create_simple_product(client, merchant, "pagination-orders", stock=100)
    variant = product["variants"][0]
    for index in range(51):
        order_for_variant(client, buyer, variant, f"pagination-order-{index:02d}")
    first = client.get("/api/orders", headers=headers(buyer), params={"page": 1, "page_size": 50})
    second = client.get("/api/orders", headers=headers(buyer), params={"page": 2, "page_size": 50})
    assert first.headers["X-Total-Count"] == "51"
    assert len(first.json()) == 50 and len(second.json()) == 1
    filtered = client.get(
        "/api/merchant/orders",
        headers=headers(merchant),
        params={"search": variant["sku"], "page": 2, "page_size": 50},
    )
    assert filtered.headers["X-Total-Count"] == "51"
    assert len(filtered.json()) == 1


def test_revenue_and_order_currencies_survive_usd_to_eur_restart(settings):
    with TestClient(create_app(settings)) as first:
        buyer = login(first, "alice")
        merchant = login(first, "merchant")
        selected = selected_variant(first)
        _, usd_order = order_for_variant(first, buyer, selected, "currency-usd-0001")
        paid = first.post(
            "/api/payments/simulator/confirm",
            headers=headers(buyer),
            json={"order_id": usd_order["id"], "outcome": "succeeded"},
        )
        assert paid.status_code == 200
        usd_total = usd_order["total_cents"]
        overview = first.get("/api/merchant/overview", headers=headers(merchant)).json()
        assert overview["revenue_by_currency"] == [{"currency": "USD", "total_cents": usd_total}]
    eur_settings = replace(settings, store_currency="EUR")
    with TestClient(create_app(eur_settings)) as restarted:
        selected = selected_variant(restarted)
        _, eur_order = order_for_variant(restarted, buyer, selected, "currency-eur-0001")
        paid = restarted.post(
            "/api/payments/simulator/confirm",
            headers=headers(buyer),
            json={"order_id": eur_order["id"], "outcome": "succeeded"},
        )
        assert paid.status_code == 200
        eur_total = eur_order["total_cents"]
        assert usd_total == eur_total == 1699
        overview = restarted.get("/api/merchant/overview", headers=headers(merchant)).json()
        assert overview["revenue_by_currency"] == [
            {"currency": "EUR", "total_cents": eur_total},
            {"currency": "USD", "total_cents": usd_total},
        ]
        assert "revenue_cents" not in overview
        orders = restarted.get("/api/orders", headers=headers(buyer)).json()
        currencies = {order["id"]: order["currency"] for order in orders}
        assert currencies[usd_order["id"]] == "USD"
        assert currencies[eur_order["id"]] == "EUR"
