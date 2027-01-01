import hashlib
import hmac
import json
import time
from urllib.parse import urlencode

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app

from conftest import headers, login


def make_init_data(bot_token="test-bot-token", auth_date=None, user=None):
    auth_date = int(time.time()) if auth_date is None else auth_date
    user = user or {"id": 123456789, "first_name": "Test", "username": "test_user"}
    values = {
        "auth_date": str(auth_date),
        "query_id": "AA-test-query",
        "user": json.dumps(user, separators=(",", ":")),
    }
    data_check_string = "\n".join(f"{key}={values[key]}" for key in sorted(values))
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    signature = hmac.new(secret, data_check_string.encode(), hashlib.sha256).hexdigest()
    return urlencode({**values, "hash": signature})


def test_telegram_auth_creates_server_side_session(client):
    init_data = make_init_data()
    response = client.post("/api/auth/telegram", json={"init_data": init_data})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["user"]["telegram_id"] == 123456789
    assert body["session_token"] != init_data
    me = client.get("/api/auth/me", headers=headers(body["session_token"]))
    assert me.status_code == 200
    assert me.json()["user"]["username"] == "test_user"


def test_forged_telegram_signature_is_rejected(client):
    init_data = make_init_data()
    forged = init_data[:-1] + ("0" if init_data[-1] != "0" else "1")
    response = client.post("/api/auth/telegram", json={"init_data": forged})
    assert response.status_code == 401


def test_expired_and_future_telegram_data_are_rejected(client):
    expired = make_init_data(auth_date=int(time.time()) - 301)
    future = make_init_data(auth_date=int(time.time()) + 120)
    assert client.post("/api/auth/telegram", json={"init_data": expired}).status_code == 401
    assert client.post("/api/auth/telegram", json={"init_data": future}).status_code == 401


def test_client_cannot_supply_identity_outside_init_data(client):
    response = client.post(
        "/api/auth/telegram",
        json={"init_data": make_init_data(), "telegram_id": 999999},
    )
    assert response.status_code == 422


def test_demo_mode_is_explicitly_disabled_in_production(tmp_path):
    settings = Settings(
        app_env="production",
        telegram_bot_token="test-bot-token",
        database_path=str(tmp_path / "production.sqlite3"),
        allow_demo_auth=True,
    )
    with TestClient(create_app(settings)) as production_client:
        response = production_client.post("/api/auth/demo", json={"user": "alice"})
        assert response.status_code == 404
        config = production_client.get("/api/config").json()
        assert config["demo_auth_enabled"] is False
        assert config["payment_simulator_enabled"] is False


def test_payment_simulator_is_disabled_for_authenticated_production_user(tmp_path):
    settings = Settings(
        app_env="production",
        telegram_bot_token="test-bot-token",
        database_path=str(tmp_path / "production-payment.sqlite3"),
        allow_demo_auth=True,
    )
    with TestClient(create_app(settings)) as production_client:
        auth = production_client.post(
            "/api/auth/telegram", json={"init_data": make_init_data()}
        )
        assert auth.status_code == 200, auth.text
        token = auth.json()["session_token"]
        response = production_client.post(
            "/api/payments/simulator/confirm",
            headers=headers(token),
            json={"order_id": 1, "outcome": "succeeded"},
        )
        assert response.status_code == 404


def test_logout_revokes_session(client):
    token = login(client)
    assert client.post("/api/auth/logout", headers=headers(token)).status_code == 200
    assert client.get("/api/auth/me", headers=headers(token)).status_code == 401


def test_expired_session_is_rejected(client, settings):
    import sqlite3

    token = login(client)
    with sqlite3.connect(settings.database_path) as connection:
        connection.execute("UPDATE sessions SET expires_at = 0")
    assert client.get("/api/auth/me", headers=headers(token)).status_code == 401
