import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
import time

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import checkout
from .config import Settings
from .db import Database
from .errors import ApiError
from .routes import router


async def _expiration_loop(database: Database) -> None:
    while True:
        await asyncio.sleep(30)
        await asyncio.to_thread(checkout.expire_pending_orders, database)


def _security_headers(response: Response) -> Response:
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self' https://telegram.org; "
        "style-src 'self' 'unsafe-inline'; img-src 'self' data: https:; "
        "connect-src 'self' https://telegram.org; frame-ancestors https://web.telegram.org https://*.telegram.org; "
        "base-uri 'self'; form-action 'self'; object-src 'none'"
    )
    return response


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    settings.validate()
    database = Database(settings.db_path)
    database.initialize(provision_demo=settings.should_seed_demo_data)
    database.validate_production(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        task = asyncio.create_task(_expiration_loop(database))
        try:
            yield
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    app = FastAPI(title="Telegram Commerce Starter", version="2.0.0", lifespan=lifespan)
    app.state.settings = settings
    app.state.db = database
    app.include_router(router)

    @app.exception_handler(ApiError)
    async def handle_api_error(request: Request, error: ApiError) -> JSONResponse:
        return JSONResponse(
            status_code=error.status_code,
            content={"detail": error.detail, "code": error.code, **error.extra},
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(request: Request, error: RequestValidationError) -> JSONResponse:
        locations = [{"location": list(item["loc"]), "type": item["type"]} for item in error.errors()]
        return JSONResponse(
            status_code=422,
            content={"detail": "Request validation failed", "code": "validation_error", "errors": locations},
        )

    @app.exception_handler(OverflowError)
    async def handle_numeric_overflow(request: Request, error: OverflowError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={"detail": "Numeric value is out of range", "code": "validation_error"},
        )

    @app.middleware("http")
    async def security_middleware(request: Request, call_next):
        content_length = request.headers.get("content-length")
        if content_length:
            try:
                too_large = int(content_length) > settings.max_request_bytes
            except ValueError:
                return _security_headers(JSONResponse(status_code=400, content={"detail": "Invalid Content-Length", "code": "validation_error"}))
            if too_large:
                return _security_headers(JSONResponse(status_code=413, content={"detail": "Request body is too large", "code": "request_too_large"}))
        if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            body = await request.body()
            if len(body) > settings.max_request_bytes:
                return _security_headers(JSONResponse(status_code=413, content={"detail": "Request body is too large", "code": "request_too_large"}))

            async def receive() -> dict:
                return {"type": "http.request", "body": body, "more_body": False}

            request._receive = receive
        path = request.url.path
        limited = path.startswith("/api/auth/") or path == "/api/orders" or path.startswith("/api/merchant/")
        if limited and request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            now = time.monotonic()
            key = (request.client.host if request.client else "unknown", path.split("/")[2] if path.startswith("/api/") else path)
            if not hasattr(app.state, "rate_windows"):
                app.state.rate_windows = {}
            window = app.state.rate_windows.setdefault(key, [])
            window[:] = [stamp for stamp in window if now - stamp < settings.rate_limit_window_seconds]
            if len(window) >= settings.rate_limit_requests:
                return _security_headers(JSONResponse(status_code=429, content={"detail": "Rate limit exceeded", "code": "rate_limited"}))
            window.append(now)
        response = await call_next(request)
        return _security_headers(response)

    dist = Path(settings.frontend_dist).expanduser().resolve() if settings.frontend_dist else None
    if dist and (dist / "index.html").is_file():
        assets = dist / "assets"
        if assets.is_dir():
            app.mount("/assets", StaticFiles(directory=assets), name="assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        async def serve_frontend(full_path: str) -> FileResponse:
            if full_path == "api" or full_path.startswith("api/"):
                raise HTTPException(status_code=404, detail="Not found")
            candidate = (dist / full_path).resolve()
            if candidate.is_file() and (candidate == dist or dist in candidate.parents):
                return FileResponse(candidate)
            return FileResponse(dist / "index.html")

    return app


app = create_app()
