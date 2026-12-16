"""
API Sentinel — Application entry point.

Run with:
    uvicorn app.main:app --reload
"""

import time
import uuid
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.v1.router import api_v1_router
from app.core.config import settings
from app.core.database import engine, get_db
from app.core.health import build_readiness_report, check_redis_and_worker
from app.core.logging import configure_logging, request_id_ctx
from app.core.telemetry import (
    http_request_duration_seconds,
    http_requests_total,
    init_opentelemetry,
    refresh_runtime_gauges,
)
from app.workers.scheduler import AsyncMonitorScheduler

configure_logging(log_format=settings.log_format, log_level=settings.log_level)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Manage application startup and shutdown lifecycle events."""
    settings.validate_security_settings()
    scheduler: AsyncMonitorScheduler | None = None
    if settings.scheduler_enabled and settings.scheduler_mode == "in_process":
        scheduler = AsyncMonitorScheduler(interval_seconds=settings.scheduler_interval_seconds)
        scheduler.start()
    try:
        yield
    finally:
        if scheduler:
            await scheduler.stop()


app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description="API monitoring and observability platform",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)

# ---- CORS Middleware ----
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
    expose_headers=["X-Request-ID"],
)


# ---- Request Correlation & Prometheus Metrics Middleware ----
@app.middleware("http")
async def observability_middleware(request: Request, call_next):
    """Attach `X-Request-ID` correlation context and record HTTP metrics."""
    incoming_id = request.headers.get("X-Request-ID", "").strip()
    request_id = incoming_id[:128] if incoming_id else str(uuid.uuid4())
    token = request_id_ctx.set(request_id)
    start_time = time.perf_counter()
    status_code = 500

    try:
        response = await call_next(request)
        status_code = response.status_code
        response.headers["X-Request-ID"] = request_id
        return response
    finally:
        elapsed_seconds = time.perf_counter() - start_time
        route_obj = request.scope.get("route")
        route_label = getattr(route_obj, "path", None) or "unmatched"
        if route_label != "/metrics":
            http_requests_total.labels(
                method=request.method,
                route=route_label,
                status_code=str(status_code),
            ).inc()
            http_request_duration_seconds.labels(
                method=request.method,
                route=route_label,
            ).observe(elapsed_seconds)
        request_id_ctx.reset(token)


init_opentelemetry(app, engine=engine)


# ---- Global Exception Handlers ----
@app.exception_handler(IntegrityError)
async def integrity_error_handler(request: Request, exc: IntegrityError):
    """Translate database integrity errors into structured 400 Bad Request."""
    return JSONResponse(
        status_code=status.HTTP_400_BAD_REQUEST,
        content={"detail": "Database integrity constraint violated"},
    )


# ---- Health & Observability Endpoints ----
@app.get("/health", tags=["System"])
async def health_check():
    """Backward-compatible system health check endpoint."""
    return {
        "status": "healthy",
        "app": settings.app_name,
        "version": settings.app_version,
    }


@app.get("/health/live", tags=["System"])
async def liveness_check():
    """Process liveness probe (never hits external dependencies)."""
    return {
        "status": "alive",
        "app": settings.app_name,
        "version": settings.app_version,
    }


@app.get("/health/ready", tags=["System"])
async def readiness_check(db: Session = Depends(get_db)):
    """Readiness probe validating database, Redis, worker heartbeat, and outbox backlog."""
    is_ready, payload = await build_readiness_report(db)
    return JSONResponse(
        status_code=status.HTTP_200_OK if is_ready else status.HTTP_503_SERVICE_UNAVAILABLE,
        content=payload,
    )


@app.get("/metrics", include_in_schema=False)
async def prometheus_metrics(db: Session = Depends(get_db)):
    """Expose Prometheus scrape endpoint with refreshed runtime gauges."""
    worker_alive: bool
    if settings.scheduler_mode == "worker":
        redis_probe = await check_redis_and_worker()
        worker_alive = bool(redis_probe.get("worker_alive"))
    else:
        worker_alive = settings.scheduler_mode == "in_process"

    refresh_runtime_gauges(db, worker_alive=worker_alive)
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)


# ---- API v1 Router ----
app.include_router(api_v1_router, prefix="/api/v1")
