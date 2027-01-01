from pathlib import Path
import sys

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "backend"))
from app.checkout import expire_pending_orders
from app.config import Settings
from app.db import Database

settings = Settings.from_env()
print(expire_pending_orders(Database(settings.db_path)))
