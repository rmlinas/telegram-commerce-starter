from dataclasses import replace
import hashlib
import hmac
import json
import sqlite3
import time

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from conftest import add_variant, create_quote, headers, login, place_quote_order
from test_auth import make_init_data


def selected_variant(client, sku="CLOUD-INK-A5"):
    product = client.get("/api/products/cloud-notebook").json()
    return next(variant for variant in product["variants"] if variant["sku"] == sku)


def make_order(client, token, key="phase2-order-0001", sku="CLOUD-INK-A5"):
    selected = selected_variant(client, sku)
    add_variant(client, token, selected["id"])
    quote = create_quote(client, token)
    response = place_quote_order(client, token, quote, key)
    assert response.status_code == 200, response.text
    return selected, quote, response.json()


def test_price_change_requires_explicit_reconfirmation(client, settings):
    token = login(client)
    selected = selected_variant(client)
    add_variant(client, token, selected["id"])
    quote = create_quote(client, token)
    with sqlite3.connect(settings.database_path) as connection:
        connection.execute("UPDATE variants SET price_cents = 11200 WHERE id = ?", (selected["id"],))
    response = place_quote_order(client, token, quote, "repriced-order-01")
    assert response.status_code == 409
    body = response.json()
    assert body["code"] == "quote_conflict"
    assert body["quote"]["subtotal_cents"] == 11200
    assert body["quote"]["total_cents"] == 11200 + quote["shipping_cents"]
    with sqlite3.connect(settings.database_path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 0
        assert connection.execute("SELECT stock FROM variants WHERE id = ?", (selected["id"],)).fetchone()[0] == selected["stock"]
    confirmed = place_quote_order(client, token, body["quote"], "repriced-order-02")
    assert confirmed.status_code == 200
    assert confirmed.json()["subtotal_cents"] == 11200


def test_multi_line_stock_failure_rolls_back_every_line(client, settings):
    token = login(client)
    first = selected_variant(client, "CLOUD-INK-A5")
    second = selected_variant(client, "CLOUD-SAND-A5")
    add_variant(client, token, first["id"])
    add_variant(client, token, second["id"])
    quote = create_quote(client, token)
    with sqlite3.connect(settings.database_path) as connection:
        connection.execute("UPDATE variants SET stock = 0 WHERE id = ?", (second["id"],))
    response = place_quote_order(client, token, quote, "rollback-order-01")
    assert response.status_code == 409
    with sqlite3.connect(settings.database_path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 0
        assert connection.execute("SELECT stock FROM variants WHERE id = ?", (first["id"],)).fetchone()[0] == first["stock"]


def test_expiry_releases_stock_once_and_rejects_late_payment(client, settings):
    token = login(client)
    selected, _, order = make_order(client, token)
    with sqlite3.connect(settings.database_path) as connection:
        connection.execute("UPDATE orders SET expires_at = 0 WHERE id = ?", (order["id"],))
    expired = client.get(f"/api/orders/{order['id']}", headers=headers(token))
    assert expired.status_code == 200
    assert expired.json()["status"] == "expired"
    assert expired.json()["reservation_released_at"] is not None
    with sqlite3.connect(settings.database_path) as connection:
        assert connection.execute("SELECT stock FROM variants WHERE id = ?", (selected["id"],)).fetchone()[0] == selected["stock"]
    late = client.post(
        "/api/payments/simulator/confirm", headers=headers(token),
        json={"order_id": order["id"], "outcome": "succeeded"},
    )
    assert late.status_code == 409
    client.get(f"/api/orders/{order['id']}", headers=headers(token))
    with sqlite3.connect(settings.database_path) as connection:
        assert connection.execute("SELECT stock FROM variants WHERE id = ?", (selected["id"],)).fetchone()[0] == selected["stock"]


def test_demo_session_is_rejected_after_production_transition(settings):
    app = create_app(settings)
    with TestClient(app) as client:
        token = login(client)
        production = replace(
            settings, app_env="production", payment_mode="none", allow_demo_auth=False,
            database_path=settings.database_path,
        )
        app.state.settings = production
        assert client.get("/api/auth/me", headers=headers(token)).status_code == 401
        with pytest.raises(RuntimeError):
            create_app(production)


def test_malformed_unicode_hash_is_controlled_401(client):
    init_data = make_init_data()
    base = init_data.split("&hash=", 1)[0]
    response = client.post("/api/auth/telegram", json={"init_data": base + "&hash=" + ("%C3%A9" * 64)})
    assert response.status_code == 401
    assert response.json()["code"] == "telegram_auth_failed"


def test_manual_payment_and_merchant_fulfilment(settings):
    manual_settings = replace(settings, payment_mode="manual")
    with TestClient(create_app(manual_settings)) as client:
        buyer = login(client, "alice")
        _, _, order = make_order(client, buyer, "manual-order-0001")
        assert client.get("/api/merchant/overview", headers=headers(buyer)).status_code == 403
        merchant = login(client, "merchant")
        assert client.get("/api/merchant/overview", headers=headers(merchant)).status_code == 200
        paid = client.post(
            f"/api/merchant/orders/{order['id']}/payment", headers=headers(merchant), json={"outcome": "succeeded"}
        )
        assert paid.status_code == 200 and paid.json()["status"] == "paid"
        for status in ("fulfilled", "dispatched", "completed"):
            response = client.post(
                f"/api/merchant/orders/{order['id']}/status", headers=headers(merchant), json={"status": status}
            )
            assert response.status_code == 200 and response.json()["status"] == status
        invalid = client.post(
            f"/api/merchant/orders/{order['id']}/status", headers=headers(merchant), json={"status": "fulfilled"}
        )
        assert invalid.status_code == 409
        detail = client.get(f"/api/merchant/orders/{order['id']}", headers=headers(merchant)).json()
        assert detail["delivery"]["street"] == "1 Demo Street"
        assert len(detail["status_history"]) >= 4


def test_merchant_product_crud_import_and_atomic_validation(settings):
    with TestClient(create_app(settings)) as client:
        merchant = login(client, "merchant")
        payload = {
            "category_id": 1, "slug": "merchant-test-product", "name": "Merchant Test Product",
            "description": "Created through the merchant API", "image_urls": ["/assets/products/test.svg"],
            "active": True,
            "options": [{"name": "Color", "values": [{"label": "Red"}, {"label": "Blue"}]}],
            "variants": [
                {"sku": "MERCHANT-RED", "name": "Red", "price_cents": 1234, "stock": 4, "option_value_ids": [], "option_selections": {"Color": "Red"}},
                {"sku": "MERCHANT-BLUE", "name": "Blue", "price_cents": 1334, "stock": 2, "option_value_ids": [], "option_selections": {"Color": "Blue"}},
            ],
        }
        created = client.post("/api/merchant/products", headers=headers(merchant), json=payload)
        assert created.status_code == 201, created.text
        product = created.json()
        assert product["variants"][0]["option_value_ids"]
        variant = product["variants"][0]
        updated = client.patch(
            f"/api/merchant/variants/{variant['id']}", headers=headers(merchant),
            json={
                "price_cents": 1400,
                "stock_delta": 3,
                "expected_stock_version": variant["stock_version"],
                "adjustment_id": "phase2-stock-adjustment-0001",
            },
        )
        assert updated.status_code == 200 and updated.json()["stock"] == 7
        assert client.get("/api/products/merchant-test-product").status_code == 200
        assert client.patch(
            f"/api/merchant/products/{product['id']}/status", headers=headers(merchant), json={"active": False}
        ).status_code == 200
        assert client.get("/api/products/merchant-test-product").status_code == 404
        import_payload = {"products": [dict(payload, slug="imported-test-product", variants=[dict(payload["variants"][0], sku="IMPORTED-RED")])]}
        before = client.get("/api/merchant/products", headers=headers(merchant)).json()
        preview = client.post("/api/merchant/import/preview", headers=headers(merchant), json=import_payload)
        assert preview.status_code == 200 and preview.json()["applied"] is False
        assert len(client.get("/api/merchant/products", headers=headers(merchant)).json()) == len(before)
        applied = client.post("/api/merchant/import/apply", headers=headers(merchant), json=import_payload)
        assert applied.status_code == 200
        invalid = {"products": [dict(payload, slug="must-rollback", variants=[dict(payload["variants"][0], sku="MERCHANT-RED")])]}
        assert client.post("/api/merchant/import/apply", headers=headers(merchant), json=invalid).status_code == 422
        assert client.get("/api/products/must-rollback").status_code == 404
        exported = client.get("/api/merchant/export.csv", headers=headers(merchant))
        assert exported.status_code == 200 and "IMPORTED-RED" in exported.text


def test_synthetic_webhook_signature_replay_and_late_event(settings):
    webhook_settings = replace(
        settings, payment_mode="synthetic_webhook", synthetic_webhook_secret="synthetic-test-secret"
    )
    with TestClient(create_app(webhook_settings)) as client:
        token = login(client)
        _, _, order = make_order(client, token, "webhook-order-0001")
        event = {"event_id": "evt_test_0001", "order_id": order["id"], "outcome": "succeeded", "occurred_at": int(time.time())}
        raw = json.dumps(event, separators=(",", ":")).encode()
        timestamp = str(int(time.time()))
        signature = hmac.new(b"synthetic-test-secret", raw, hashlib.sha256).hexdigest()
        request_headers = {
            "Content-Type": "application/json", "X-Synthetic-Timestamp": timestamp,
            "X-Synthetic-Signature": signature,
        }
        first = client.post("/api/webhooks/payments/synthetic", content=raw, headers=request_headers)
        assert first.status_code == 200 and first.json()["status"] == "paid"
        replay = client.post("/api/webhooks/payments/synthetic", content=raw, headers=request_headers)
        assert replay.status_code == 200 and replay.json()["status"] == "paid"
        with sqlite3.connect(settings.database_path) as connection:
            assert connection.execute("SELECT COUNT(*) FROM payments").fetchone()[0] == 1
        bad = client.post("/api/webhooks/payments/synthetic", content=raw, headers={**request_headers, "X-Synthetic-Signature": "0" * 64})
        assert bad.status_code == 401
        _, _, late_order = make_order(client, token, "webhook-order-0002")
        with sqlite3.connect(settings.database_path) as connection:
            connection.execute("UPDATE orders SET expires_at = 0 WHERE id = ?", (late_order["id"],))
        assert client.get(f"/api/orders/{late_order['id']}", headers=headers(token)).json()["status"] == "expired"
        late_event = {"event_id": "evt_test_0002", "order_id": late_order["id"], "outcome": "succeeded", "occurred_at": int(time.time())}
        late_raw = json.dumps(late_event, separators=(",", ":")).encode()
        late_signature = hmac.new(b"synthetic-test-secret", late_raw, hashlib.sha256).hexdigest()
        late = client.post(
            "/api/webhooks/payments/synthetic", content=late_raw,
            headers={"Content-Type": "application/json", "X-Synthetic-Timestamp": timestamp, "X-Synthetic-Signature": late_signature},
        )
        assert late.status_code == 409
        assert client.get(f"/api/orders/{late_order['id']}", headers=headers(token)).json()["status"] == "expired"


def test_order_is_blocked_before_stock_change_without_payment_mode(settings):
    no_payment = replace(settings, payment_mode="none")
    with TestClient(create_app(no_payment)) as client:
        token = login(client)
        selected = selected_variant(client)
        add_variant(client, token, selected["id"])
        quote = create_quote(client, token)
        response = place_quote_order(client, token, quote, "no-payment-order")
        assert response.status_code == 503
        assert response.json()["code"] == "payment_not_configured"
        with sqlite3.connect(settings.database_path) as connection:
            assert connection.execute("SELECT stock FROM variants WHERE id = ?", (selected["id"],)).fetchone()[0] == selected["stock"]
            assert connection.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 0
