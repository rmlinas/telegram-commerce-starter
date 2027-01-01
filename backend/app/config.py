from dataclasses import dataclass
import os
from pathlib import Path


def _env_bool(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    return int(os.getenv(name, str(default)))


@dataclass(frozen=True)
class Settings:
    app_env: str = "development"
    telegram_bot_token: str = ""
    database_path: str = "data/demo.sqlite3"
    session_ttl_seconds: int = 3600
    telegram_auth_max_age_seconds: int = 300
    allow_demo_auth: bool = False
    payment_mode: str = "none"
    frontend_dist: str | None = None
    seed_demo_data: bool | None = None
    merchant_telegram_ids: tuple[int, ...] = ()
    store_name: str = "Mini Market"
    store_currency: str = "USD"
    store_locale: str = "en-US"
    payment_reservation_seconds: int = 900
    checkout_quote_seconds: int = 300
    synthetic_webhook_secret: str = ""
    max_request_bytes: int = 1048576
    rate_limit_requests: int = 60
    rate_limit_window_seconds: int = 60

    @classmethod
    def from_env(cls) -> "Settings":
        app_env = os.getenv("APP_ENV", "development").strip().lower()
        default_database = "data/production.sqlite3" if app_env == "production" else "data/demo.sqlite3"
        merchant_ids = tuple(
            int(value.strip())
            for value in os.getenv("MERCHANT_TELEGRAM_IDS", "").split(",")
            if value.strip()
        )
        settings = cls(
            app_env=app_env,
            telegram_bot_token=os.getenv("TELEGRAM_BOT_TOKEN", ""),
            database_path=os.getenv("DATABASE_PATH", default_database),
            session_ttl_seconds=_env_int("SESSION_TTL_SECONDS", 3600),
            telegram_auth_max_age_seconds=_env_int("TELEGRAM_AUTH_MAX_AGE_SECONDS", 300),
            allow_demo_auth=_env_bool("ALLOW_DEMO_AUTH"),
            payment_mode=os.getenv("PAYMENT_MODE", "none").strip().lower(),
            frontend_dist=os.getenv("FRONTEND_DIST") or None,
            seed_demo_data=None if os.getenv("SEED_DEMO_DATA") is None else _env_bool("SEED_DEMO_DATA"),
            merchant_telegram_ids=merchant_ids,
            store_name=os.getenv("STORE_NAME", "Mini Market").strip(),
            store_currency=os.getenv("STORE_CURRENCY", "USD").strip().upper(),
            store_locale=os.getenv("STORE_LOCALE", "en-US").strip(),
            payment_reservation_seconds=_env_int("PAYMENT_RESERVATION_SECONDS", 900),
            checkout_quote_seconds=_env_int("CHECKOUT_QUOTE_SECONDS", 300),
            synthetic_webhook_secret=os.getenv("SYNTHETIC_WEBHOOK_SECRET", ""),
            max_request_bytes=_env_int("MAX_REQUEST_BYTES", 1048576),
            rate_limit_requests=_env_int("RATE_LIMIT_REQUESTS", 60),
            rate_limit_window_seconds=_env_int("RATE_LIMIT_WINDOW_SECONDS", 60),
        )
        settings.validate()
        return settings

    def validate(self) -> None:
        if self.app_env not in {"development", "production"}:
            raise ValueError("APP_ENV must be development or production")
        if not 60 <= self.session_ttl_seconds <= 2_592_000:
            raise ValueError("SESSION_TTL_SECONDS must be between 60 and 2592000")
        if not 1 <= self.telegram_auth_max_age_seconds <= 86400:
            raise ValueError("TELEGRAM_AUTH_MAX_AGE_SECONDS must be between 1 and 86400")
        if self.payment_mode not in {"none", "simulator", "manual", "synthetic_webhook"}:
            raise ValueError("Unsupported PAYMENT_MODE")
        if self.app_env == "production" and not self.telegram_bot_token:
            raise ValueError("TELEGRAM_BOT_TOKEN is required in production")
        if self.app_env == "production" and self.seed_demo_data is True:
            raise ValueError("SEED_DEMO_DATA cannot be enabled in production")
        if self.app_env == "production" and self.payment_mode not in {"none", "manual"}:
            raise ValueError("Production payment mode must be none or manual")
        if self.app_env == "production" and self.payment_mode == "manual" and not self.merchant_telegram_ids:
            raise ValueError("MERCHANT_TELEGRAM_IDS must configure a merchant for production manual payments")
        if self.payment_mode == "synthetic_webhook" and not self.synthetic_webhook_secret:
            raise ValueError("SYNTHETIC_WEBHOOK_SECRET is required for synthetic_webhook mode")
        if not 60 <= self.payment_reservation_seconds <= 86_400 or not 10 <= self.checkout_quote_seconds <= 3_600:
            raise ValueError("Payment reservation or quote lifetime is outside the allowed bounds")
        if self.store_currency not in {"USD", "EUR", "GBP"}:
            raise ValueError("Unsupported store currency")
        if not self.store_name or not self.store_locale:
            raise ValueError("Store name and locale are required")
        if self.max_request_bytes < 1024 or self.max_request_bytes > 10485760:
            raise ValueError("MAX_REQUEST_BYTES must be between 1 KiB and 10 MiB")
        if self.rate_limit_requests < 1 or self.rate_limit_window_seconds < 1:
            raise ValueError("Rate limit values must be positive")

    @property
    def demo_auth_enabled(self) -> bool:
        return self.app_env == "development" and self.allow_demo_auth

    @property
    def should_seed_demo_data(self) -> bool:
        return self.app_env == "development" and self.seed_demo_data is not False

    @property
    def payment_simulator_enabled(self) -> bool:
        return self.app_env == "development" and self.payment_mode == "simulator"

    @property
    def manual_payments_enabled(self) -> bool:
        return self.payment_mode == "manual" and (bool(self.merchant_telegram_ids) or self.demo_auth_enabled)

    @property
    def synthetic_webhook_enabled(self) -> bool:
        return self.app_env == "development" and self.payment_mode == "synthetic_webhook"

    @property
    def payment_workflow_configured(self) -> bool:
        return self.payment_simulator_enabled or self.manual_payments_enabled or self.synthetic_webhook_enabled

    @property
    def db_path(self) -> Path:
        return Path(self.database_path).expanduser().resolve()
