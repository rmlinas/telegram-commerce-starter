import json
from pathlib import Path
import sys

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "backend"))

from app.config import Settings
from app.main import create_app

app = create_app(Settings(database_path=str(root / "data" / "openapi.sqlite3"), allow_demo_auth=True))
destination = root / "docs" / "openapi.json"
destination.write_text(json.dumps(app.openapi(), indent=2, sort_keys=True) + "\n", encoding="utf-8")
print(destination)
