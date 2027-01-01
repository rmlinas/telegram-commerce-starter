import argparse
from pathlib import Path
import sys

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "backend"))
from app.config import Settings
from app.db import Database

parser = argparse.ArgumentParser()
parser.add_argument("destination")
args = parser.parse_args()
settings = Settings.from_env()
Database(settings.db_path).backup(args.destination)
print(args.destination)
