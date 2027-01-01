import time

from .checkout import expire_pending_orders
from .config import Settings
from .db import Database


def main() -> None:
    settings = Settings.from_env()
    database = Database(settings.db_path)
    while True:
        expire_pending_orders(database)
        time.sleep(30)


if __name__ == "__main__":
    main()
