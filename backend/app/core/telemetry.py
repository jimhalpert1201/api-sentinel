"""
API Sentinel — Prometheus Metrics & OpenTelemetry Tracing.

Defines low-cardinality Prometheus counters/histograms/gauges and idempotent
OpenTelemetry instrumentation for FastAPI, HTTPX, and SQLAlchemy.
"""

import logging

from fastapi import FastAPI
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from prometheus_client import Counter, Gauge, Histogram
from sqlalchemy import Engine, func
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.monitor import Monitor
from app.models.webhook_outbox import WebhookOutbox

logger = logging.getLogger(__name__)

# ---- Prometheus Metrics (Default Registry) ----
http_requests_total = Counter(
    "api_sentinel_http_requests_total",
    "Total HTTP requests processed by API Sentinel",
    ["method", "route", "status_code"],
)

http_request_duration_seconds = Histogram(
    "api_sentinel_http_request_duration_seconds",
    "HTTP request latency in seconds",
    ["method", "route"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0),
)

probes_total = Counter(
    "api_sentinel_probes_total",
    "Total synthetic monitor probes executed",
    ["outcome"],
)

probe_duration_seconds = Histogram(
    "api_sentinel_probe_duration_seconds",
    "Synthetic monitor probe execution time in seconds",
    buckets=(0.01, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0),
)

webhook_deliveries_total = Counter(
    "api_sentinel_webhook_deliveries_total",
    "Total incident webhook delivery attempts by outcome",
    ["outcome"],
)

outbox_pending_gauge = Gauge(
    "api_sentinel_webhook_outbox_pending",
    "Webhook outbox entries waiting or retrying delivery",
)

monitors_active_gauge = Gauge(
    "api_sentinel_monitors_active",
    "Number of active monitors configured in the database",
)

worker_alive_gauge = Gauge(
    "api_sentinel_worker_heartbeat_alive",
    "Worker heartbeat status (1 = fresh heartbeat or in-process scheduler, 0 = stale)",
)

_httpx_instrumented = False
_sqlalchemy_instrumented = False
_tracer_provider_configured = False


def refresh_runtime_gauges(db: Session, *, worker_alive: bool | None = None) -> None:
    """Refresh database-backed and worker gauges before serving `/metrics`."""
    try:
        active_monitors = (
            db.query(func.count(Monitor.id)).filter(Monitor.is_active.is_(True)).scalar()
        )
        monitors_active_gauge.set(int(active_monitors or 0))

        pending_outbox = (
            db.query(func.count(WebhookOutbox.id))
            .filter(WebhookOutbox.status.in_(["pending", "retrying"]))
            .scalar()
        )
        outbox_pending_gauge.set(int(pending_outbox or 0))
    except Exception:
        logger.warning("Failed to refresh DB runtime gauges", exc_info=True)

    if worker_alive is not None:
        worker_alive_gauge.set(1.0 if worker_alive else 0.0)


def init_opentelemetry(app: FastAPI, engine: Engine | None = None) -> bool:
    """
    Configure OpenTelemetry tracing for FastAPI, HTTPX, and SQLAlchemy.

    Exports spans over OTLP HTTP only when `OTEL_EXPORTER_OTLP_ENDPOINT` is set,
    keeping local dev, unit tests, and CI offline-safe.
    """
    global _httpx_instrumented, _sqlalchemy_instrumented, _tracer_provider_configured

    if not settings.otel_enabled:
        return False

    if not _tracer_provider_configured:
        resource = Resource.create(
            {
                "service.name": "api-sentinel-backend",
                "service.version": settings.app_version,
            }
        )
        provider = TracerProvider(resource=resource)
        if settings.otel_exporter_otlp_endpoint:
            exporter = OTLPSpanExporter(endpoint=settings.otel_exporter_otlp_endpoint)
            provider.add_span_processor(BatchSpanProcessor(exporter))
        trace.set_tracer_provider(provider)
        _tracer_provider_configured = True

    if not getattr(app.state, "_otel_instrumented", False):
        FastAPIInstrumentor.instrument_app(
            app,
            excluded_urls="health,health/live,health/ready,metrics",
        )
        app.state._otel_instrumented = True

    if not _httpx_instrumented:
        HTTPXClientInstrumentor().instrument()
        _httpx_instrumented = True

    if engine is not None and not _sqlalchemy_instrumented:
        SQLAlchemyInstrumentor().instrument(engine=engine)
        _sqlalchemy_instrumented = True

    return True
