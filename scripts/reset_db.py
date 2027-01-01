import argparse
from pathlib import Path
import sys

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "backend"))
from app.config import Settings

parser = argparse.ArgumentParser()
parser.add_argument("--yes", action="store_true")
args = parser.parse_args()
settings = Settings.from_env()
if settings.app_env == "production":
    raise SystemExit("Refusing to reset a production database")
if not args.yes:
    raise SystemExit("Pass --yes to reset the development database")
for suffix in ("", "-wal", "-shm"):
    Path(str(settings.db_path) + suffix).unlink(missing_ok=True)
print("Development database reset")
