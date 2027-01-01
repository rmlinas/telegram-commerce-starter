from datetime import datetime, timezone
import hashlib
import hmac
import json
import secrets
import sqlite3
import string
import time
from urllib.parse import parse_qsl

from fastapi import Depends, HTTPException, Request

from .config import Settings
from .db import Database
from .dependencies import get_db, get_settings


class TelegramAuthError(ValueError):
    pass


def validate_telegram_init_data(
    init_data: str,
    bot_token: str,
    max_age_seconds: int,
    now: int | None = None,
) -> tuple[dict, str]:
    if not bot_token:
        raise TelegramAuthError("Telegram authentication is not configured")
    if len(init_data.encode("utf-8")) > 16384:
        raise TelegramAuthError("initData is too large")
    try:
        pairs = parse_qsl(init_data, keep_blank_values=True, strict_parsing=True)
    except (ValueError, UnicodeError) as error:
        raise TelegramAuthError("Malformed initData") from error
    if not pairs:
        raise TelegramAuthError("Empty initData")
    keys = [key for key, _ in pairs]
    if len(keys) != len(set(keys)):
        raise TelegramAuthError("Duplicate initData fields")
    values = dict(pairs)
    received_hash = values.pop("hash", None)
    if not received_hash or "auth_date" not in values or "user" not in values:
        raise TelegramAuthError("Missing required initData fields")
    if len(received_hash) != 64 or any(character not in string.hexdigits for character in received_hash):
        raise TelegramAuthError("Malformed initData hash")
    try:
        auth_date = int(values["auth_date"])
        user = json.loads(values["user"])
    except (ValueError, UnicodeError, json.JSONDecodeError) as error:
        raise TelegramAuthError("Malformed initData fields") from error
    current_time = int(time.time()) if now is None else now
    if auth_date > current_time + 60:
        raise TelegramAuthError("initData auth_date is in the future")
    if current_time - auth_date > max_age_seconds:
        raise TelegramAuthError("initData is expired")
    if (
        not isinstance(user, dict)
        or type(user.get("id")) is not int
        or not 0 < user["id"] <= 9_223_372_036_854_775_807
    ):
        raise TelegramAuthError("Invalid Telegram user")
    first_name = user.get("first_name")
    last_name = user.get("last_name")
    username = user.get("username")
    if not isinstance(first_name, str) or not first_name.strip() or len(first_name) > 120:
        raise TelegramAuthError("Invalid Telegram user")
    if last_name is not None and (not isinstance(last_name, str) or len(last_name) > 120):
        raise TelegramAuthError("Invalid Telegram user")
    if username is not None and (not isinstance(username, str) or len(username) > 32):
        raise TelegramAuthError("Invalid Telegram user")
    normalized = dict(user)
    normalized["first_name"] = first_name.strip()
    normalized["last_name"] = last_name.strip() if isinstance(last_name, str) else None
    normalized["username"] = username.strip() if isinstance(username, str) else None
    data_check_string = "\n".join(f"{key}={values[key]}" for key in sorted(values))
    secret_key = hmac.new(b"WebAppData", bot_token.encode("utf-8"), hashlib.sha256).digest()
    calculated_hash = hmac.new(secret_key, data_check_string.encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(calculated_hash, received_hash.lower()):
        raise TelegramAuthError("Invalid initData signature")
    replay_hash = hashlib.sha256(data_check_string.encode("utf-8")).hexdigest()
    return normalized, replay_hash


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _public_user(row, is_staff: bool | None = None) -> dict:
    return {
        "id": row["id"],
        "telegram_id": row["telegram_id"],
        "first_name": row["first_name"],
        "last_name": row["last_name"],
        "username": row["username"],
        "is_staff": bool(row["is_staff"] if is_staff is None else is_staff),
        "demo": row["demo_key"] is not None,
    }


def create_session(
    db: Database,
    settings: Settings,
    identity: dict,
    demo_key: str | None = None,
    init_data_hash: str | None = None,
) -> tuple[str, dict]:
    if demo_key is not None and settings.app_env == "production":
        raise TelegramAuthError("Demo identities are forbidden in production")
    token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    now = int(time.time())
    is_staff = (
        demo_key == "demo-merchant" and settings.demo_auth_enabled
        if demo_key is not None
        else identity.get("id") in settings.merchant_telegram_ids
    )
    with db.write(immediate=True) as connection:
        if init_data_hash is not None:
            try:
                connection.execute(
                    "INSERT INTO telegram_auth_replays (init_data_hash, expires_at, created_at) VALUES (?, ?, ?)",
                    (init_data_hash, now + settings.telegram_auth_max_age_seconds, now),
                )
            except sqlite3.IntegrityError as error:
                raise TelegramAuthError("initData replay detected") from error
        if demo_key is not None:
            connection.execute(
                """INSERT INTO users (demo_key, first_name, last_name, username, is_staff, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(demo_key) DO UPDATE SET
                    first_name = excluded.first_name,
                    last_name = excluded.last_name,
                    username = excluded.username,
                    is_staff = excluded.is_staff""",
                (
                    demo_key,
                    identity.get("first_name", "Demo"),
                    identity.get("last_name"),
                    identity.get("username"),
                    int(is_staff),
                    _utc_now(),
                ),
            )
            row = connection.execute("SELECT * FROM users WHERE demo_key = ?", (demo_key,)).fetchone()
        else:
            connection.execute(
                """INSERT INTO users
                (telegram_id, first_name, last_name, username, is_staff, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(telegram_id) DO UPDATE SET
                    first_name = excluded.first_name,
                    last_name = excluded.last_name,
                    username = excluded.username,
                    is_staff = excluded.is_staff""",
                (
                    identity["id"],
                    identity.get("first_name", "Telegram"),
                    identity.get("last_name"),
                    identity.get("username"),
                    int(is_staff),
                    _utc_now(),
                ),
            )
            row = connection.execute("SELECT * FROM users WHERE telegram_id = ?", (identity["id"],)).fetchone()
        connection.execute(
            "INSERT INTO sessions (token_hash, user_id, expires_at, created_at) VALUES (?, ?, ?, ?)",
            (token_hash, row["id"], now + settings.session_ttl_seconds, now),
        )
        return token, _public_user(row)


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def current_user(
    request: Request,
    db: Database = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    authorization = request.headers.get("authorization", "")
    if not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Authentication required")
    token = authorization[7:].strip()
    if not token or len(token) > 512:
        raise HTTPException(status_code=401, detail="Invalid session")
    with db.read() as connection:
        row = connection.execute(
            """SELECT u.* FROM sessions s
            JOIN users u ON u.id = s.user_id
            WHERE s.token_hash = ? AND s.expires_at > ?""",
            (token_digest(token), int(time.time())),
        ).fetchone()
    if row is None or (settings.app_env == "production" and row["demo_key"] is not None):
        raise HTTPException(status_code=401, detail="Session expired, revoked, or invalid for this environment")
    if row["demo_key"] is not None:
        is_staff = row["demo_key"] == "demo-merchant" and settings.demo_auth_enabled
    else:
        is_staff = row["telegram_id"] in settings.merchant_telegram_ids
    return _public_user(row, is_staff)


def revoke_session(db: Database, request: Request) -> None:
    authorization = request.headers.get("authorization", "")
    if authorization.startswith("Bearer "):
        token = authorization[7:].strip()
        if token:
            with db.write(immediate=True) as connection:
                connection.execute("DELETE FROM sessions WHERE token_hash = ?", (token_digest(token),))


def require_merchant(user: dict = Depends(current_user)) -> dict:
    if not user["is_staff"]:
        raise HTTPException(status_code=403, detail="Merchant authorization required")
    return user
