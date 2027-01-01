from dataclasses import replace
import hashlib
import hmac
import json
import sqlite3
import time
from urllib.parse import parse_qsl, urlencode

from fastapi.testclient import TestClient

from app.main import create_app
from conftest import add_address, add_variant, address_payload, create_quote, headers, login, place_quote_order
from test_auth import make_init_data


def selected_variant(client, sku="CLOUD-INK-A5"):
    product = client.get("/api/products/cloud-notebook").json()
    return next(variant for variant in product["variants"] if variant["sku"] == sku)


def make_order(client, token, key="acceptance-order-0001"):
    selected = selected_variant(client)
    add_variant(client, token, selected["id"])
    quote = create_quote(client, token)
    response = place_quote_order(client, token, quote, key)
    assert response.status_code == 200, response.text
    return selected, quote, response.json()


def product_payload(slug="acceptance-product"):
    return {
        "category_id": 1,
        "slug": slug,
        "name": "Acceptance Product",
        "description": "Synthetic merchant acceptance product",
        "image_urls": [],
        "active": True,
        "options": [{"name": "Color", "values": [{"label": "Red"}, {"label": "Blue"}]}],
        "variants": [
            {
                "sku": f"{slug.upper()}-RED", "name": "Red", "price_cents": 1200, "stock": 4,
                "option_value_ids": [], "option_selections": {"Color": "Red"},
            },
            {
                "sku": f"{slug.upper()}-BLUE", "name": "Blue", "price_cents": 1300, "stock": 3,
                "option_value_ids": [], "option_selections": {"Color": "Blue"},
            },
        ],
    }


def test_telegram_replay_hash_is_canonical_and_identity_shape_is_bounded(client):
    init_data = make_init_data()
    assert client.post("/api/auth/telegram", json={"init_data": init_data}).status_code == 200
    reordered = urlencode(list(reversed(parse_qsl(init_data, keep_blank_values=True))))
    replay = client.post("/api/auth/telegram", json={"init_data": reordered})
    assert replay.status_code == 401
    assert replay.json()["code"] == "telegram_auth_failed"
    for user in (
        {"id": 123, "first_name": {"unexpected": "object"}},
        {"id": 2**63, "first_name": "Too large"},
        {"id": 123, "first_name": "   "},
    ):
        response = client.post("/api/auth/telegram", json={"init_data": make_init_data(user=user)})
        assert response.status_code == 401
        assert response.json()["code"] == "telegram_auth_failed"


def test_cart_cumulative_limit_and_deactivated_product_are_enforced(client, settings):
    token = login(client)
    selected = selected_variant(client)
    with sqlite3.connect(settings.database_path) as connection:
        connection.execute("UPDATE variants SET stock = 100 WHERE id = ?", (selected["id"],))
    add_variant(client, token, selected["id"], quantity=15)
    response = client.post(
        "/api/cart/items", headers=headers(token), json={"variant_id": selected["id"], "quantity": 15}
    )
    assert response.status_code == 422
    cart = client.get("/api/cart", headers=headers(token)).json()
    item_id = cart["items"][0]["id"]
    with sqlite3.connect(settings.database_path) as connection:
        connection.execute("UPDATE products SET active = 0 WHERE id = (SELECT product_id FROM variants WHERE id = ?)", (selected["id"],))
    response = client.patch(f"/api/cart/items/{item_id}", headers=headers(token), json={"quantity": 2})
    assert response.status_code == 409


def test_buyer_cannot_use_another_users_quote_order_cart_or_payment(client):
    alice = login(client, "alice")
    bob = login(client, "bob")
    selected = selected_variant(client)
    cart = add_variant(client, alice, selected["id"])
    item_id = cart["items"][0]["id"]
    address_id = add_address(client, alice)
    quote = create_quote(client, alice)
    order = place_quote_order(client, alice, quote, "alice-acceptance-order").json()
    assert client.patch(f"/api/cart/items/{item_id}", headers=headers(bob), json={"quantity": 1}).status_code == 404
    assert client.delete(f"/api/cart/items/{item_id}", headers=headers(bob)).status_code == 404
    assert client.get(f"/api/orders/{order['id']}", headers=headers(bob)).status_code == 404
    assert client.post(f"/api/orders/{order['id']}/cancel", headers=headers(bob)).status_code == 404
    assert client.post(
        "/api/payments/simulator/confirm", headers=headers(bob), json={"order_id": order["id"], "outcome": "succeeded"}
    ).status_code == 404
    bob_quote = place_quote_order(client, bob, quote, "bob-acceptance-order")
    assert bob_quote.status_code == 404
    assert address_id not in [row["id"] for row in client.get("/api/addresses", headers=headers(bob)).json()]


def test_every_merchant_route_rejects_a_buyer(client):
    buyer = login(client, "alice")
    payload = product_payload()
    requests = [
        ("GET", "/api/merchant/overview", None),
        ("GET", "/api/merchant/products", None),
        ("POST", "/api/merchant/products", payload),
        ("GET", "/api/merchant/products/1", None),
        ("PUT", "/api/merchant/products/1", payload),
        ("PATCH", "/api/merchant/products/1/status", {"active": False}),
        ("PATCH", "/api/merchant/variants/1", {"price_cents": 1200}),
        ("POST", "/api/merchant/categories", {"slug": "buyer-forbidden", "name": "Forbidden", "description": "Forbidden"}),
        ("PATCH", "/api/merchant/categories/1", {"slug": "stationery", "name": "Stationery", "description": "Forbidden"}),
        ("GET", "/api/merchant/shipping-methods", None),
        ("POST", "/api/merchant/shipping-methods", {"name": "Forbidden", "description": "Forbidden", "price_cents": 1, "active": True}),
        ("PATCH", "/api/merchant/shipping-methods/1", {"name": "Forbidden", "description": "Forbidden", "price_cents": 1, "active": True}),
        ("POST", "/api/merchant/import/preview", {"products": [payload]}),
        ("POST", "/api/merchant/import/apply", {"products": [payload]}),
        ("GET", "/api/merchant/export", None),
        ("GET", "/api/merchant/export.csv", None),
        ("GET", "/api/merchant/orders", None),
        ("GET", "/api/merchant/orders/1", None),
        ("POST", "/api/merchant/orders/1/status", {"status": "fulfilled"}),
        ("POST", "/api/merchant/orders/1/payment", {"outcome": "succeeded"}),
        ("GET", "/api/merchant/inventory", None),
    ]
    for method, path, body in requests:
        response = client.request(method, path, headers=headers(buyer), json=body)
        assert response.status_code == 403, (method, path, response.status_code, response.text)


def test_payment_failure_is_exactly_once_and_outcome_cannot_be_rewritten(client, settings):
    token = login(client)
    selected, _, order = make_order(client, token, "payment-failure-0001")
    failed = client.post(
        "/api/payments/simulator/confirm", headers=headers(token), json={"order_id": order["id"], "outcome": "failed"}
    )
    assert failed.status_code == 200 and failed.json()["status"] == "cancelled"
    with sqlite3.connect(settings.database_path) as connection:
        assert connection.execute("SELECT stock FROM variants WHERE id = ?", (selected["id"],)).fetchone()[0] == selected["stock"]
    duplicate = client.post(
        "/api/payments/simulator/confirm", headers=headers(token), json={"order_id": order["id"], "outcome": "failed"}
    )
    assert duplicate.status_code == 200 and duplicate.json()["id"] == order["id"]
    rewritten = client.post(
        "/api/payments/simulator/confirm", headers=headers(token), json={"order_id": order["id"], "outcome": "succeeded"}
    )
    assert rewritten.status_code == 409
    with sqlite3.connect(settings.database_path) as connection:
        assert connection.execute("SELECT stock FROM variants WHERE id = ?", (selected["id"],)).fetchone()[0] == selected["stock"]
        assert connection.execute("SELECT COUNT(*) FROM inventory_events WHERE reason = 'reservation_released'").fetchone()[0] == 1


def test_paid_order_cannot_be_cancelled_without_a_refund_workflow(client, settings):
    token = login(client)
    merchant = login(client, "merchant")
    selected, _, order = make_order(client, token, "paid-cancel-0001")
    assert client.post(
        "/api/payments/simulator/confirm", headers=headers(token), json={"order_id": order["id"], "outcome": "succeeded"}
    ).status_code == 200
    assert client.post(f"/api/orders/{order['id']}/cancel", headers=headers(token)).status_code == 409
    assert client.post(
        f"/api/merchant/orders/{order['id']}/status", headers=headers(merchant), json={"status": "cancelled"}
    ).status_code == 409
    with sqlite3.connect(settings.database_path) as connection:
        assert connection.execute("SELECT stock FROM variants WHERE id = ?", (selected["id"],)).fetchone()[0] == selected["stock"] - 1
        assert connection.execute("SELECT stock_state FROM orders WHERE id = ?", (order["id"],)).fetchone()[0] == "consumed"


def test_restart_recovers_pending_order_and_idempotent_retry(settings):
    with TestClient(create_app(settings)) as first:
        token = login(first)
        _, quote, order = make_order(first, token, "restart-order-0001")
    with TestClient(create_app(settings)) as restarted:
        recovered = restarted.get(f"/api/orders/{order['id']}", headers=headers(token))
        assert recovered.status_code == 200 and recovered.json()["status"] == "pending_payment"
        retry = place_quote_order(restarted, token, quote, "restart-order-0001")
        assert retry.status_code == 200 and retry.json()["id"] == order["id"]
        paid = restarted.post(
            "/api/payments/simulator/confirm", headers=headers(token), json={"order_id": order["id"], "outcome": "succeeded"}
        )
        assert paid.status_code == 200 and paid.json()["status"] == "paid"


def test_active_product_change_conflicts_without_writing_order(client, settings):
    token = login(client)
    selected = selected_variant(client)
    add_variant(client, token, selected["id"])
    quote = create_quote(client, token)
    with sqlite3.connect(settings.database_path) as connection:
        connection.execute("UPDATE products SET active = 0 WHERE id = (SELECT product_id FROM variants WHERE id = ?)", (selected["id"],))
    response = place_quote_order(client, token, quote, "inactive-product-0001")
    assert response.status_code == 409 and response.json()["code"] == "quote_conflict"
    with sqlite3.connect(settings.database_path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 0
        assert connection.execute("SELECT stock FROM variants WHERE id = ?", (selected["id"],)).fetchone()[0] == selected["stock"]


def test_request_limits_validation_and_security_headers(settings):
    limited = replace(settings, max_request_bytes=1024, rate_limit_requests=2)
    with TestClient(create_app(limited)) as client:
        oversized = client.post("/api/auth/demo", json={"user": "alice", "padding": "x" * 2048})
        assert oversized.status_code == 413
        first = client.post("/api/auth/demo", json={"user": "alice"})
        assert first.status_code == 200
        assert first.headers["content-security-policy"]
        assert first.headers["x-content-type-options"] == "nosniff"
        assert client.post("/api/auth/demo", json={"user": "bob"}).status_code == 200
        assert client.post("/api/auth/demo", json={"user": "alice"}).status_code == 429
    with TestClient(create_app(settings)) as client:
        token = login(client)
        invalid = address_payload()
        invalid["full_name"] = "   "
        assert client.post("/api/addresses", headers=headers(token), json=invalid).status_code == 422
        merchant = login(client, "merchant")
        assert client.post(
            "/api/merchant/shipping-methods", headers=headers(merchant),
            json={"name": "Bad", "description": "Bad", "price_cents": 10**30, "active": True},
        ).status_code == 422
        assert client.get("/api/merchant/products/9223372036854775808", headers=headers(merchant)).status_code == 422


def test_merchant_edits_options_skus_and_searches_orders(client):
    merchant = login(client, "merchant")
    created = client.post("/api/merchant/products", headers=headers(merchant), json=product_payload())
    assert created.status_code == 201, created.text
    product = created.json()
    option = product["options"][0]
    values = [{"id": value["id"], "label": value["label"]} for value in option["values"]]
    variants = [
        {
            "id": variant["id"], "sku": variant["sku"], "name": variant["name"],
            "price_cents": variant["price_cents"], "stock": variant["stock"],
            "option_value_ids": variant["option_value_ids"], "option_selections": {},
        }
        for variant in product["variants"]
    ]
    edit = {
        "category_id": product["category_id"], "slug": product["slug"], "name": "Edited acceptance product",
        "description": product["description"], "image_urls": [], "active": True,
        "options": [{"id": option["id"], "name": "Colour", "values": values + [{"label": "Green"}]}],
        "variants": variants,
    }
    omitted = dict(edit, variants=variants[:1])
    assert client.put(f"/api/merchant/products/{product['id']}", headers=headers(merchant), json=omitted).status_code == 409
    variants[0]["sku"] = "ACCEPTANCE-EDITED-RED"
    variants[0]["price_cents"] = 1400
    values.append({"label": "Green"})
    edit["options"][0]["values"] = values
    variants.append({
        "sku": "ACCEPTANCE-GREEN", "name": "Green", "price_cents": 1500, "stock": 2,
        "option_value_ids": [], "option_selections": {"Colour": "Green"},
    })
    updated = client.put(f"/api/merchant/products/{product['id']}", headers=headers(merchant), json=edit)
    assert updated.status_code == 200, updated.text
    assert len(updated.json()["variants"]) == 3
    assert updated.json()["variants"][0]["sku"] == "ACCEPTANCE-EDITED-RED"
    category = client.post(
        "/api/merchant/categories", headers=headers(merchant),
        json={"slug": "acceptance-category", "name": "Acceptance", "description": "Synthetic"},
    )
    assert category.status_code == 201
    assert client.patch(
        f"/api/merchant/categories/{category.json()['id']}", headers=headers(merchant),
        json={"slug": "acceptance-category", "name": "Edited", "description": "Synthetic"},
    ).status_code == 200
    shipping = client.post(
        "/api/merchant/shipping-methods", headers=headers(merchant),
        json={"name": "Acceptance shipping", "description": "Synthetic", "price_cents": 250, "active": True},
    )
    assert shipping.status_code == 201
    assert client.patch(
        f"/api/merchant/shipping-methods/{shipping.json()['id']}", headers=headers(merchant),
        json={"name": "Edited shipping", "description": "Synthetic", "price_cents": 300, "active": False},
    ).status_code == 200


def test_merchant_order_search_and_status_filter(client):
    buyer = login(client, "alice")
    merchant = login(client, "merchant")
    _, _, order = make_order(client, buyer, "merchant-search-0001")
    sku = order["items"][0]["sku"]
    by_sku = client.get("/api/merchant/orders", headers=headers(merchant), params={"search": sku})
    assert by_sku.status_code == 200
    assert [row["id"] for row in by_sku.json()] == [order["id"]]
    by_buyer = client.get("/api/merchant/orders", headers=headers(merchant), params={"search": "demo_alice"})
    assert order["id"] in [row["id"] for row in by_buyer.json()]
    filtered = client.get("/api/merchant/orders", headers=headers(merchant), params={"status": "paid"})
    assert order["id"] not in [row["id"] for row in filtered.json()]


def test_synthetic_webhook_rejects_changed_replay_payload_and_stale_timestamp(settings):
    webhook_settings = replace(settings, payment_mode="synthetic_webhook", synthetic_webhook_secret="synthetic-test-secret")
    with TestClient(create_app(webhook_settings)) as client:
        token = login(client)
        _, _, order = make_order(client, token, "webhook-acceptance-0001")
        event = {"event_id": "evt_acceptance_0001", "order_id": order["id"], "outcome": "succeeded", "occurred_at": int(time.time())}
        raw = json.dumps(event, separators=(",", ":")).encode()
        timestamp = str(int(time.time()))
        signature = hmac.new(b"synthetic-test-secret", raw, hashlib.sha256).hexdigest()
        request_headers = {"Content-Type": "application/json", "X-Synthetic-Timestamp": timestamp, "X-Synthetic-Signature": signature}
        assert client.post("/api/webhooks/payments/synthetic", content=raw, headers=request_headers).status_code == 200
        changed = dict(event, outcome="failed")
        changed_raw = json.dumps(changed, separators=(",", ":")).encode()
        changed_signature = hmac.new(b"synthetic-test-secret", changed_raw, hashlib.sha256).hexdigest()
        changed_response = client.post(
            "/api/webhooks/payments/synthetic", content=changed_raw,
            headers={**request_headers, "X-Synthetic-Signature": changed_signature},
        )
        assert changed_response.status_code == 409
        stale = dict(event, event_id="evt_acceptance_stale", occurred_at=int(time.time()) - 1000)
        stale_raw = json.dumps(stale, separators=(",", ":")).encode()
        stale_signature = hmac.new(b"synthetic-test-secret", stale_raw, hashlib.sha256).hexdigest()
        stale_response = client.post(
            "/api/webhooks/payments/synthetic", content=stale_raw,
            headers={"Content-Type": "application/json", "X-Synthetic-Timestamp": timestamp, "X-Synthetic-Signature": stale_signature},
        )
        assert stale_response.status_code == 401
