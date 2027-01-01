import argparse
from pathlib import Path
import sys

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "backend"))
from app.config import Settings
from app.db import Database

parser = argparse.ArgumentParser()
parser.add_argument("source")
parser.add_argument("--yes", action="store_true")
args = parser.parse_args()
if not args.yes:
    raise SystemExit("Pass --yes to restore the configured database")
settings = Settings.from_env()
Database(settings.db_path).restore(args.source)
print("Database restored from backup")
