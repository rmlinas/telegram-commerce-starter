import hashlib
import hmac
import secrets
import string
import time
from typing import Protocol

from .checkout import record_payment
from .db import Database
from .errors import ApiError


class PaymentProvider(Protocol):
    def confirm(self, db: Database, order_id: int, user_id: int, outcome: str) -> dict:
        ...


class SimulatorPaymentProvider:
    provider_name = "local-simulator"

    def confirm(self, db: Database, order_id: int, user_id: int, outcome: str) -> dict:
        with db.read() as connection:
            order = connection.execute("SELECT user_id FROM orders WHERE id = ?", (order_id,)).fetchone()
        if order is None or order["user_id"] != user_id:
            raise ApiError(404, "Order not found")
        return record_payment(
            db, order_id, outcome, self.provider_name, f"sim_{secrets.token_hex(16)}", actor_user_id=user_id
        )


class ManualPaymentProvider:
    provider_name = "manual-merchant"

    def confirm(self, db: Database, order_id: int, user_id: int, outcome: str) -> dict:
        return record_payment(db, order_id, outcome, self.provider_name, f"manual_{secrets.token_hex(16)}", actor_user_id=user_id)


def verify_synthetic_signature(raw_body: bytes, signature: str, timestamp: str, secret: str, now: int | None = None) -> None:
    if len(signature) != 64 or any(character not in string.hexdigits for character in signature):
        raise ApiError(401, "Invalid webhook signature", code="invalid_signature")
    if not timestamp.isdigit():
        raise ApiError(401, "Invalid webhook timestamp", code="invalid_signature")
    current = int(time.time()) if now is None else now
    if abs(current - int(timestamp)) > 300:
        raise ApiError(401, "Webhook timestamp is outside the replay window", code="invalid_signature")
    expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, signature.lower()):
        raise ApiError(401, "Invalid webhook signature", code="invalid_signature")
