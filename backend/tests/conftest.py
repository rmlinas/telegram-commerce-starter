import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


@pytest.fixture
def settings(tmp_path):
    return Settings(
        app_env="development",
        telegram_bot_token="test-bot-token",
        database_path=str(tmp_path / "test.sqlite3"),
        session_ttl_seconds=3600,
        telegram_auth_max_age_seconds=300,
        allow_demo_auth=True,
        payment_mode="simulator",
    )


@pytest.fixture
def app(settings):
    return create_app(settings)


@pytest.fixture
def client(app):
    with TestClient(app) as test_client:
        yield test_client


def login(client, user="alice"):
    response = client.post("/api/auth/demo", json={"user": user})
    assert response.status_code == 200, response.text
    return response.json()["session_token"]


def headers(token):
    return {"Authorization": f"Bearer {token}"}


def address_payload(name="Alice Demo"):
    return {
        "full_name": name,
        "street": "1 Demo Street",
        "city": "Test City",
        "postal_code": "10001",
        "country": "US",
        "phone": "+10000000000",
    }


def add_address(client, token, name="Alice Demo"):
    response = client.post("/api/addresses", headers=headers(token), json=address_payload(name))
    assert response.status_code == 201, response.text
    return response.json()["id"]


def add_variant(client, token, variant_id, quantity=1):
    response = client.post(
        "/api/cart/items", headers=headers(token), json={"variant_id": variant_id, "quantity": quantity}
    )
    assert response.status_code == 200, response.text
    return response.json()


def create_quote(client, token, shipping_method_id=1, name="Alice Demo"):
    response = client.post(
        "/api/checkout/quote",
        headers=headers(token),
        json={"address": address_payload(name), "shipping_method_id": shipping_method_id},
    )
    assert response.status_code == 200, response.text
    return response.json()


def place_quote_order(client, token, quote, key, **overrides):
    payload = {
        "quote_id": quote["quote_id"],
        "seen_total_cents": quote["total_cents"],
        "seen_version": quote["version"],
        **overrides,
    }
    return client.post(
        "/api/orders", headers={**headers(token), "Idempotency-Key": key}, json=payload
    )
