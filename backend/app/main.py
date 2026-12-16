"""
API Sentinel — Application entry point.

Run with:
    uvicorn app.main:app --reload
"""

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError

from app.api.v1.router import api_v1_router
from app.core.config import settings
from app.workers.scheduler import AsyncMonitorScheduler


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
    allow_headers=["Authorization", "Content-Type"],
)


# ---- Global Exception Handlers ----
@app.exception_handler(IntegrityError)
async def integrity_error_handler(request: Request, exc: IntegrityError):
    """Translate database integrity errors into structured 400 Bad Request."""
    return JSONResponse(
        status_code=status.HTTP_400_BAD_REQUEST,
        content={"detail": "Database integrity constraint violated"},
    )


# ---- Health Check ----
@app.get("/health", tags=["System"])
async def health_check():
    """System health check endpoint."""
    return {
        "status": "healthy",
        "app": settings.app_name,
        "version": settings.app_version,
    }


# ---- API v1 Router ----
app.include_router(api_v1_router, prefix="/api/v1")
