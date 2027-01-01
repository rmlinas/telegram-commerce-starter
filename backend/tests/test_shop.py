from concurrent.futures import ThreadPoolExecutor
import sqlite3

from fastapi.testclient import TestClient

from conftest import add_variant, create_quote, headers, login, place_quote_order


def variant_id(client, sku="CLOUD-INK-A5"):
    product = client.get("/api/products/cloud-notebook").json()
    return next(variant for variant in product["variants"] if variant["sku"] == sku)


def test_catalog_search_filter_and_variant_details(client):
    response = client.get("/api/products", params={"search": "notebook", "category": "stationery"})
    assert response.status_code == 200
    slugs = [product["slug"] for product in response.json()]
    assert "cloud-notebook" in slugs and "field-note-set" in slugs
    assert response.headers["X-Total-Count"] == str(len(slugs))
    detail = client.get("/api/products/cloud-notebook").json()
    assert len(detail["options"]) == 2
    assert len(detail["variants"]) == 4
    assert detail["image_urls"]
    assert all("price_cents" in variant for variant in detail["variants"])


def test_cart_uses_server_prices_and_enforces_stock(client):
    token = login(client)
    selected = variant_id(client)
    cart = add_variant(client, token, selected["id"], quantity=2)
    item = cart["items"][0]
    assert item["unit_price_cents"] == selected["price_cents"]
    assert item["line_total_cents"] == selected["price_cents"] * 2
    response = client.post(
        "/api/cart/items",
        headers=headers(token),
        json={"variant_id": selected["id"], "quantity": 1, "unit_price_cents": 1},
    )
    assert response.status_code == 422
    response = client.patch(f"/api/cart/items/{item['id']}", headers=headers(token), json={"quantity": 999})
    assert response.status_code == 422
    response = client.patch(f"/api/cart/items/{item['id']}", headers=headers(token), json={"quantity": 6})
    assert response.status_code == 409


def test_order_flow_is_idempotent_and_clears_cart(client):
    token = login(client)
    selected = variant_id(client)
    add_variant(client, token, selected["id"], quantity=2)
    quote = create_quote(client, token)
    first = place_quote_order(client, token, quote, "checkout-key-0001")
    assert first.status_code == 200, first.text
    order = first.json()
    assert order["status"] == "pending_payment"
    assert order["subtotal_cents"] == selected["price_cents"] * 2
    assert order["total_cents"] == order["subtotal_cents"] + quote["shipping_cents"]
    assert order["delivery"]["country"] == "US"
    assert order["shipping_method_id"] == quote["shipping_method_id"]
    assert order["items"][0]["sku"] == selected["sku"]
    assert client.get("/api/cart", headers=headers(token)).json()["items"] == []
    duplicate = place_quote_order(client, token, quote, "checkout-key-0001")
    assert duplicate.status_code == 200
    assert duplicate.json()["id"] == order["id"]
    conflict = place_quote_order(client, token, quote, "checkout-key-0001", seen_total_cents=1)
    assert conflict.status_code == 409
    paid = client.post(
        "/api/payments/simulator/confirm",
        headers=headers(token),
        json={"order_id": order["id"], "outcome": "succeeded"},
    )
    assert paid.status_code == 200
    assert paid.json()["status"] == "paid"
    history = client.get("/api/orders", headers=headers(token)).json()
    assert history[0]["id"] == order["id"]
    assert history[0]["payment"]["provider"] == "local-simulator"


def test_order_cannot_access_another_users_order_or_cart(client):
    alice = login(client, "alice")
    bob = login(client, "bob")
    selected = variant_id(client)
    add_variant(client, alice, selected["id"])
    alice_cart = client.get("/api/cart", headers=headers(alice)).json()
    item_id = alice_cart["items"][0]["id"]
    assert client.patch(f"/api/cart/items/{item_id}", headers=headers(bob), json={"quantity": 1}).status_code == 404
    quote = create_quote(client, alice)
    order = place_quote_order(client, alice, quote, "alice-order-0001").json()
    assert client.get(f"/api/orders/{order['id']}", headers=headers(bob)).status_code == 404
    assert client.get("/api/orders", headers=headers(bob)).json() == []


def test_order_request_cannot_override_total(client):
    token = login(client)
    selected = variant_id(client)
    add_variant(client, token, selected["id"])
    quote = create_quote(client, token)
    response = place_quote_order(client, token, quote, "price-hack-0001", total_cents=1)
    assert response.status_code == 422


def test_concurrent_purchases_cannot_oversell(settings):
    from app.main import create_app

    app = create_app(settings)
    with TestClient(app) as first_client, TestClient(app) as second_client:
        alice = login(first_client, "alice")
        bob = login(second_client, "bob")
        selected = variant_id(first_client, "CLOUD-INK-A4")
        add_variant(first_client, alice, selected["id"])
        add_variant(second_client, bob, selected["id"])
        with sqlite3.connect(settings.database_path) as connection:
            connection.execute("UPDATE variants SET stock = 1 WHERE id = ?", (selected["id"],))
        alice_quote = create_quote(first_client, alice)
        bob_quote = create_quote(second_client, bob, name="Bob Demo")

        def place(client, token, quote, key):
            return place_quote_order(client, token, quote, key)

        with ThreadPoolExecutor(max_workers=2) as executor:
            responses = list(
                executor.map(
                    lambda args: place(*args),
                    [
                        (first_client, alice, alice_quote, "race-alice-0001"),
                        (second_client, bob, bob_quote, "race-bob-00001"),
                    ],
                )
            )
        assert sorted(response.status_code for response in responses) == [200, 409]
        with sqlite3.connect(settings.database_path) as connection:
            assert connection.execute("SELECT stock FROM variants WHERE id = ?", (selected["id"],)).fetchone()[0] == 0
            assert connection.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 1
