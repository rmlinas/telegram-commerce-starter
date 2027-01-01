import gzip
import json
from pathlib import Path
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "backend"))
from app.config import Settings
from app.db import Database
from app.main import create_app


def percentile(values: list[float], percentile_value: float) -> float:
    if not values:
        return 0
    ordered = sorted(values)
    index = min(len(ordered) - 1, int(len(ordered) * percentile_value))
    return round(ordered[index] * 1000, 2)


def main() -> None:
    database_path = root / "data" / "benchmark.sqlite3"
    for suffix in ("", "-wal", "-shm"):
        Path(str(database_path) + suffix).unlink(missing_ok=True)
    settings = Settings(
        database_path=str(database_path), telegram_bot_token="benchmark-token",
        allow_demo_auth=True, payment_mode="simulator",
    )
    app = create_app(settings)
    query_count = {"value": 0}
    original_connect = Database.connect

    def counted_connect(self):
        connection = original_connect(self)
        connection.set_trace_callback(lambda _: query_count.__setitem__("value", query_count["value"] + 1))
        return connection

    Database.connect = counted_connect
    try:
        with TestClient(app) as client:
            buyer = client.post("/api/auth/demo", json={"user": "alice"}).json()["session_token"]
            merchant = client.post("/api/auth/demo", json={"user": "merchant"}).json()["session_token"]
            buyer_headers = {"Authorization": f"Bearer {buyer}"}
            merchant_headers = {"Authorization": f"Bearer {merchant}"}
            product = client.get("/api/products/cloud-notebook").json()
            variant = product["variants"][0]
            client.post("/api/cart/items", headers=buyer_headers, json={"variant_id": variant["id"], "quantity": 1})
            quote = client.post("/api/checkout/quote", headers=buyer_headers, json={
                "address": {"full_name": "Benchmark", "street": "1 Test Way", "city": "Test City", "postal_code": "10001", "country": "US", "phone": ""},
                "shipping_method_id": 1,
            }).json()
            client.post("/api/orders", headers={**buyer_headers, "Idempotency-Key": "benchmark-order-0001"}, json={
                "quote_id": quote["quote_id"], "seen_total_cents": quote["total_cents"], "seen_version": quote["version"],
            })
            endpoints = [
                ("catalog", "/api/products", {}),
                ("product_detail", "/api/products/cloud-notebook", {}),
                ("buyer_orders", "/api/orders", buyer_headers),
                ("merchant_orders", "/api/merchant/orders", merchant_headers),
                ("merchant_products", "/api/merchant/products", merchant_headers),
                ("merchant_export", "/api/merchant/export", merchant_headers),
            ]
            results = {}
            for name, path, request_headers in endpoints:
                query_count["value"] = 0
                started = time.perf_counter()
                response = client.get(path, headers=request_headers)
                cold_ms = (time.perf_counter() - started) * 1000
                cold_queries = query_count["value"]
                assert response.status_code == 200, response.text
                warm_ms = []
                warm_queries = []
                for _ in range(12):
                    query_count["value"] = 0
                    started = time.perf_counter()
                    response = client.get(path, headers=request_headers)
                    warm_ms.append(time.perf_counter() - started)
                    warm_queries.append(query_count["value"])
                    assert response.status_code == 200
                results[name] = {
                    "cold_ms": round(cold_ms, 2), "cold_queries": cold_queries,
                    "warm_p50_ms": percentile(warm_ms, 0.50), "warm_p95_ms": percentile(warm_ms, 0.95),
                    "warm_queries": statistics.median(warm_queries),
                }
            database = Database(database_path)
            concurrent_ms = []
            def read_product():
                started = time.perf_counter()
                with database.read() as connection:
                    connection.execute("SELECT * FROM products LIMIT 10").fetchall()
                concurrent_ms.append(time.perf_counter() - started)
            with ThreadPoolExecutor(max_workers=8) as executor:
                list(executor.map(lambda _: read_product(), range(32)))
            bundle = []
            for asset in sorted((root / "dist" / "assets").glob("*")):
                if asset.suffix not in {".js", ".css"}:
                    continue
                content = asset.read_bytes()
                bundle.append({"file": asset.name, "bytes": len(content), "gzip_bytes": len(gzip.compress(content))})
            output = {
                "environment": "synthetic local SQLite and TestClient; not a production benchmark",
                "endpoints": results,
                "concurrent_sqlite_reads": {
                    "operations": 32, "workers": 8,
                    "p50_ms": percentile(concurrent_ms, 0.50), "p95_ms": percentile(concurrent_ms, 0.95),
                },
                "browser_bundle": bundle,
            }
            destination = root / "docs" / "performance-results.json"
            if destination.exists():
                previous = json.loads(destination.read_text(encoding="utf-8"))
                if "phase1_baseline" in previous:
                    output["phase1_baseline"] = previous["phase1_baseline"]
            destination.write_text(json.dumps(output, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            print(json.dumps(output, indent=2, sort_keys=True))
    finally:
        Database.connect = original_connect


if __name__ == "__main__":
    main()
