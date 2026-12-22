import asyncio
import sys
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

import redis.asyncio as aioredis
from fastapi import APIRouter, FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.audit.router import router as audit_router
from app.auth.router import router as auth_router
from app.core.config import get_settings
from app.core.db import dispose_engines, get_async_app_engine, tenant_org_id_var
from app.core.errors import register_error_handlers
from app.core.logging import configure_logging, get_logger, request_id_var
from app.core.telemetry import HTTP_REQUEST_DURATION_SECONDS, HTTP_REQUESTS_TOTAL, render_metrics
from app.documents.router import router as documents_router
from app.events.router import router as events_router
from app.export.router import router as export_router
from app.metrics.router import router as metrics_router
from app.organisations.router import router as organisations_router
from app.review.router import router as review_router

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

logger = get_logger(__name__)

health_router = APIRouter(prefix="/health", tags=["health"])


@health_router.get("/live")
async def health_live() -> dict[str, str]:
    return {"status": "ok"}


@health_router.get("/ready")
async def health_ready() -> Response:
    settings = get_settings()
    checks: dict[str, str] = {}
    ok = True

    try:
        engine = get_async_app_engine()
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        checks["db"] = "ok"
    except Exception:
        checks["db"] = "error"
        ok = False

    client = aioredis.from_url(settings.redis_url, socket_connect_timeout=2, socket_timeout=2)
    try:
        await client.ping()
        checks["redis"] = "ok"
    except Exception:
        checks["redis"] = "error"
        ok = False
    finally:
        await client.close()

    return JSONResponse(
        status_code=200 if ok else 503,
        content={"status": "ready" if ok else "degraded", "checks": checks},
    )


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    configure_logging()
    get_settings()
    logger.info("app.starting")
    yield
    await dispose_engines()
    logger.info("app.stopped")


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging()

    app = FastAPI(
        title="LedgerLens API",
        version="0.1.0",
        openapi_url="/api/v1/openapi.json",
        docs_url="/api/v1/docs" if settings.app_env != "production" else None,
        redoc_url=None,
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[settings.app_base_url],
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "X-CSRF-Token", "X-Request-ID"],
    )

    @app.middleware("http")
    async def request_context_and_security_headers(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        req_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        req_token = request_id_var.set(req_id)
        org_token = tenant_org_id_var.set(None)
        started = time.monotonic()
        try:
            response = await call_next(request)
        finally:
            elapsed = time.monotonic() - started
            tenant_org_id_var.reset(org_token)
            request_id_var.reset(req_token)
        route = request.scope.get("route")
        route_path = getattr(route, "path", request.url.path)
        HTTP_REQUESTS_TOTAL.labels(
            method=request.method, route=route_path, status_code=str(response.status_code)
        ).inc()
        HTTP_REQUEST_DURATION_SECONDS.labels(method=request.method, route=route_path).observe(
            elapsed
        )
        response.headers["X-Request-ID"] = req_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        if not request.url.path.startswith("/api/v1/docs"):
            response.headers["Content-Security-Policy"] = (
                "default-src 'none'; frame-ancestors 'none'"
            )
        return response

    register_error_handlers(app)

    @app.get("/metrics", include_in_schema=False)
    async def prometheus_metrics() -> Response:
        data, content_type = render_metrics()
        return Response(content=data, media_type=content_type)

    api_v1 = APIRouter(prefix="/api/v1")
    api_v1.include_router(health_router)
    api_v1.include_router(auth_router)
    api_v1.include_router(organisations_router)
    api_v1.include_router(documents_router)
    api_v1.include_router(review_router)
    api_v1.include_router(export_router)
    api_v1.include_router(audit_router)
    api_v1.include_router(metrics_router)
    api_v1.include_router(events_router)
    app.include_router(api_v1)

    return app


app = create_app()
