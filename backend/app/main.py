"""Application factory. Run with `uvicorn app.main:create_app --factory`."""

import logging
import secrets
import threading
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, OperationalError

from app.api import admin, auth, chat, documents
from app.api.deps import Db
from app.config import get_settings
from app.errors import AppError
from app.ingestion import worker
from app.llm.chat_models import get_chat_model
from app.observability import HTTP_REQUESTS, HTTP_SECONDS, request_id, setup_logging
from app.retrieval.embedder import get_embedder
from app.retrieval.reranker import get_reranker

logger = logging.getLogger(__name__)

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Cross-Origin-Resource-Policy": "same-origin",
}


def _error(status: int, code: str, message: str, headers: dict[str, str] | None = None) -> JSONResponse:
    body = {"error": {"code": code, "message": message, "request_id": request_id.get()}}
    return JSONResponse(body, status_code=status, headers=headers)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    stop = threading.Event()
    thread = None
    if get_settings().run_worker_in_api:
        thread = threading.Thread(target=worker.run, args=(stop,), name="ingestion", daemon=True)
        thread.start()
    # Loads the reranker now, so the first question doesn't wait for it.
    threading.Thread(target=_warm_up, name="warm-up", daemon=True).start()
    yield
    stop.set()
    if thread:
        thread.join(timeout=10)


def _warm_up() -> None:
    try:
        get_reranker().score("warm up", ["warm up"])
    except Exception:  # noqa: BLE001 - readiness reports it; the API can still start
        logger.exception("Could not load the reranker")


def create_app() -> FastAPI:
    settings = get_settings()
    setup_logging(settings.log_level)
    docs = not settings.is_production
    app = FastAPI(
        title="Hybrid RAG Chatbot",
        version="2.0.0",
        lifespan=lifespan,
        openapi_url="/api/openapi.json" if docs else None,
        docs_url="/api/docs" if docs else None,
        redoc_url=None,
    )
    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_credentials=True,
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
            allow_headers=["Authorization", "Content-Type"],
        )
    _add_middleware(app)
    _add_error_handlers(app)
    for module in (auth, chat, documents, admin):
        app.include_router(module.router)
    _add_operations(app)
    return app


def _add_middleware(app: FastAPI) -> None:
    @app.middleware("http")
    async def observe(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        token = request_id.set(uuid.uuid4().hex[:16])
        started = time.perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            for name, value in SECURITY_HEADERS.items():
                if not (name == "Content-Security-Policy" and request.url.path == "/api/docs"):
                    response.headers.setdefault(name, value)
            if get_settings().is_production:
                response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
            response.headers["X-Request-ID"] = request_id.get()
            return response
        finally:
            route = getattr(request.scope.get("route"), "path", "unmatched")
            HTTP_REQUESTS.labels(request.method, route, status).inc()
            HTTP_SECONDS.labels(route).observe(time.perf_counter() - started)
            request_id.reset(token)

    @app.middleware("http")
    async def limit_body(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        """Refuses oversized bodies before they are read; uploads get room for their form fields."""
        uploading = request.url.path == "/api/documents"
        limit = (get_settings().max_upload_mb + 1) * 1024 * 1024 if uploading else 256 * 1024
        if request.method in ("POST", "PUT", "PATCH"):
            length = request.headers.get("content-length")
            if length is None and "transfer-encoding" in request.headers:
                return _error(411, "length_required", "Send a Content-Length header.")
            if length is not None and (not length.isdigit() or int(length) > limit):
                return _error(413, "body_too_large", "This request is too large.")
        return await call_next(request)


def _add_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def app_error(_: Request, exc: AppError) -> JSONResponse:
        return _error(exc.status, exc.code, exc.message, exc.headers)

    @app.exception_handler(RequestValidationError)
    async def invalid(_: Request, exc: RequestValidationError) -> JSONResponse:
        # Field names and reasons only: echoing the input could repeat a password.
        problems = "; ".join(
            f"{'.'.join(str(p) for p in e['loc'][1:])}: {e['msg']}".lstrip(": ") for e in exc.errors()
        )
        return _error(422, "invalid_request", problems)

    @app.exception_handler(OperationalError)
    async def database_down(_: Request, __: OperationalError) -> JSONResponse:
        logger.exception("Database unavailable")
        return _error(503, "unavailable", "The service is temporarily unavailable.", {"Retry-After": "5"})

    @app.exception_handler(Exception)
    async def unexpected(_: Request, exc: Exception) -> JSONResponse:
        logger.error("Unhandled error", exc_info=exc)
        return _error(500, "internal", "Something went wrong. Please try again.")


def _add_operations(app: FastAPI) -> None:
    @app.get("/health/live", tags=["operations"])
    def live() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/health/ready", tags=["operations"])
    def ready(db: Db) -> JSONResponse:
        """503 only when the database is down: without a model, chats and documents can still be read."""
        try:
            db.execute(text("SELECT 1 FROM alembic_version"))
            database = True
        except DBAPIError:  # also when the tables are missing
            database = False
        checks = {
            "database": database,
            "language_model": get_chat_model().healthy(),
            "embedding_model": get_embedder().healthy(),
        }
        status = "ok" if all(checks.values()) else "degraded" if database else "unavailable"
        return JSONResponse({"status": status, "checks": checks}, status_code=200 if database else 503)

    @app.get("/metrics", tags=["operations"], include_in_schema=False)
    def metrics(request: Request) -> Response:
        """Needs the METRICS_TOKEN as a bearer token; hidden when none is configured."""
        expected = get_settings().metrics_token.get_secret_value()
        given = request.headers.get("authorization", "").removeprefix("Bearer ")
        if not expected or not secrets.compare_digest(given.encode(), expected.encode()):
            return _error(404, "not_found", "Not found.")
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
