"""Tests for Phase 2 observability, readiness probes, logging, metrics, and retention."""

import json
import logging
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from app.core import health as health_module
from app.core.config import settings
from app.core.logging import JsonLogFormatter, RequestIdFilter, request_id_ctx
from app.core.telemetry import (
    probes_total,
    webhook_deliveries_total,
)
from app.models.check_result import CheckResult
from app.models.incident import Incident
from app.models.monitor import Monitor
from app.models.user import User
from app.models.webhook_outbox import WebhookOutbox
from app.schemas.check_result import CheckExecutionResult
from app.services.check_service import run_monitor_check
from app.services.metrics_service import _compute_latency_percentiles, prune_old_check_results
from app.services.webhook_service import deliver_outbox_entry
from app.workers import arq_worker


def test_liveness_endpoint(client):
    """Verify `/health/live` succeeds independently of external dependencies."""
    resp = client.get("/health/live")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "alive"
    assert data["app"] == settings.app_name
    assert data["version"] == settings.app_version


def test_readiness_endpoint_healthy(client):
    """Verify `/health/ready` reports ready with DB and outbox checks passing."""
    resp = client.get("/health/ready")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ready"
    assert data["checks"]["database"]["status"] == "ok"
    assert data["checks"]["outbox"]["status"] == "ok"
    assert data["checks"]["outbox"]["pending"] == 0


def test_readiness_endpoint_returns_503_on_db_failure(client, monkeypatch):
    """Verify `/health/ready` returns 503 when database connectivity check fails."""
    monkeypatch.setattr(
        health_module,
        "check_database_health",
        lambda _db: {"status": "error", "detail": "connection refused"},
    )
    resp = client.get("/health/ready")
    assert resp.status_code == 503
    data = resp.json()
    assert data["status"] == "degraded"
    assert data["checks"]["database"]["status"] == "error"
    assert data["checks"]["outbox"]["status"] == "unknown"


def test_readiness_worker_mode_reports_redis_and_heartbeat(client, monkeypatch):
    """Verify `/health/ready` checks Redis, queue depth, and worker heartbeat in worker mode."""
    monkeypatch.setattr(settings, "scheduler_mode", "worker")
    monkeypatch.setattr(
        health_module,
        "check_redis_and_worker",
        AsyncMock(
            return_value={
                "status": "ok",
                "queue_depth": 3,
                "worker_alive": True,
                "last_heartbeat": "2026-12-16T00:00:00+00:00",
            }
        ),
    )

    resp = client.get("/health/ready")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ready"
    assert data["checks"]["redis"]["status"] == "ok"
    assert data["checks"]["worker"]["alive"] is True
    assert data["checks"]["worker"]["queue_depth"] == 3

    monkeypatch.setattr(
        health_module,
        "check_redis_and_worker",
        AsyncMock(
            return_value={
                "status": "error",
                "detail": "redis timeout",
                "queue_depth": None,
                "worker_alive": False,
                "last_heartbeat": None,
            }
        ),
    )
    down_resp = client.get("/health/ready")
    assert down_resp.status_code == 503
    assert down_resp.json()["status"] == "degraded"


def test_request_id_correlation_header(client):
    """Verify `X-Request-ID` is generated automatically and echoed when provided."""
    generated = client.get("/health/live")
    assert generated.status_code == 200
    assert "X-Request-ID" in generated.headers
    assert len(generated.headers["X-Request-ID"]) >= 8

    echoed = client.get("/health/live", headers={"X-Request-ID": "trace-corr-42"})
    assert echoed.status_code == 200
    assert echoed.headers["X-Request-ID"] == "trace-corr-42"


def test_json_log_formatter_includes_correlation_id():
    """Verify JsonLogFormatter outputs structured JSON including active request_id."""
    formatter = JsonLogFormatter()
    req_filter = RequestIdFilter()
    record = logging.LogRecord(
        name="api_sentinel.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="probe completed for %s",
        args=("service-a",),
        exc_info=None,
    )

    token = request_id_ctx.set("req-json-99")
    try:
        assert req_filter.filter(record) is True
        formatted = formatter.format(record)
    finally:
        request_id_ctx.reset(token)

    parsed = json.loads(formatted)
    assert parsed["level"] == "INFO"
    assert parsed["logger"] == "api_sentinel.test"
    assert parsed["message"] == "probe completed for service-a"
    assert parsed["request_id"] == "req-json-99"
    assert "timestamp" in parsed


def test_metrics_endpoint_exposes_prometheus_series(client):
    """Verify `/metrics` renders Prometheus text metrics after handling traffic."""
    client.get("/health/live")
    resp = client.get("/metrics")
    assert resp.status_code == 200
    assert "text/plain" in resp.headers["content-type"]

    body = resp.text
    assert "api_sentinel_http_requests_total" in body
    assert "api_sentinel_http_request_duration_seconds" in body
    assert "api_sentinel_monitors_active" in body
    assert "api_sentinel_webhook_outbox_pending" in body
    assert "api_sentinel_worker_heartbeat_alive" in body


@pytest.mark.asyncio
async def test_probe_and_webhook_counters_increment(db_session):
    """Verify probe execution and webhook outbox delivery update Prometheus counters."""
    user = User(username="obs_user", email="obs@example.com", hashed_password="x")
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)

    monitor = Monitor(
        user_id=user.id,
        name="Obs API",
        url="https://example.com/health",
        http_method="GET",
        expected_status_code=200,
    )
    db_session.add(monitor)
    db_session.commit()
    db_session.refresh(monitor)

    before_success = probes_total.labels(outcome="success")._value.get()
    with patch(
        "app.services.check_service.execute_http_probe",
        AsyncMock(
            return_value=CheckExecutionResult(
                status_code=200,
                response_time_ms=42.5,
                is_successful=True,
                error_message=None,
            )
        ),
    ):
        await run_monitor_check(db=db_session, monitor=monitor)

    after_success = probes_total.labels(outcome="success")._value.get()
    assert after_success == before_success + 1.0

    before_blocked = probes_total.labels(outcome="blocked")._value.get()
    with patch(
        "app.services.check_service.execute_http_probe",
        AsyncMock(
            return_value=CheckExecutionResult(
                status_code=None,
                response_time_ms=1.0,
                is_successful=False,
                error_message="Blocked outbound target: private IP",
            )
        ),
    ):
        await run_monitor_check(db=db_session, monitor=monitor)
    assert probes_total.labels(outcome="blocked")._value.get() == before_blocked + 1.0

    incident = Incident(
        monitor_id=monitor.id,
        status="open",
        cause="consecutive_failures",
    )
    db_session.add(incident)
    db_session.commit()
    db_session.refresh(incident)

    outbox = WebhookOutbox(
        incident_id=incident.id,
        monitor_id=monitor.id,
        webhook_url="https://hooks.example.com/alert",
        payload_json={
            "event": "incident_created",
            "incident_id": str(incident.id),
            "monitor_id": str(monitor.id),
            "monitor_name": monitor.name,
            "monitor_url": monitor.url,
            "status": "open",
            "cause": "consecutive_failures",
            "started_at": datetime.now(UTC).isoformat(),
        },
        status="pending",
    )
    db_session.add(outbox)
    db_session.commit()
    db_session.refresh(outbox)

    before_delivered = webhook_deliveries_total.labels(outcome="delivered")._value.get()
    with patch("app.services.webhook_service.send_incident_webhook", AsyncMock(return_value=True)):
        delivered = await deliver_outbox_entry(db=db_session, outbox_id=outbox.id)

    assert delivered is True
    assert (
        webhook_deliveries_total.labels(outcome="delivered")._value.get() == before_delivered + 1.0
    )


def test_prune_old_check_results_retains_recent_rows(db_session):
    """Verify batched retention deletes rows older than cutoff while keeping recent ones."""
    user = User(username="ret_user", email="ret@example.com", hashed_password="x")
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)

    monitor = Monitor(
        user_id=user.id,
        name="Retention API",
        url="https://example.com/health",
        http_method="GET",
        expected_status_code=200,
    )
    db_session.add(monitor)
    db_session.commit()
    db_session.refresh(monitor)

    now = datetime.now(UTC)
    for i in range(5):
        db_session.add(
            CheckResult(
                monitor_id=monitor.id,
                status_code=200,
                response_time_ms=10.0 + i,
                is_successful=True,
                checked_at=now - timedelta(days=95 + i),
            )
        )
    recent = CheckResult(
        monitor_id=monitor.id,
        status_code=200,
        response_time_ms=15.0,
        is_successful=True,
        checked_at=now - timedelta(days=2),
    )
    db_session.add(recent)
    db_session.commit()

    deleted = prune_old_check_results(db=db_session, retention_days=90, batch_size=2)
    assert deleted == 5

    remaining = db_session.query(CheckResult).filter(CheckResult.monitor_id == monitor.id).all()
    assert len(remaining) == 1
    assert remaining[0].id == recent.id


def test_postgres_percentile_cont_query_path():
    """Verify PostgreSQL dialect selects SQL percentile_cont aggregates cleanly."""
    mock_db = MagicMock()
    mock_db.bind.dialect.name = "postgresql"
    mock_db.query.return_value.filter.return_value.one.return_value = (12.345, 45.678, 99.123)

    p50, p95, p99 = _compute_latency_percentiles(
        db=mock_db,
        monitor_id="00000000-0000-0000-0000-000000000001",
        cutoff=datetime.now(UTC) - timedelta(hours=24),
        successful_checks=50,
    )
    assert (p50, p95, p99) == (12.35, 45.68, 99.12)


@pytest.mark.asyncio
async def test_worker_heartbeat_and_retention_cron(monkeypatch):
    """Verify worker startup publishes heartbeat and retention cron invokes pruning."""
    fake_redis = MagicMock()
    fake_redis.set = AsyncMock(return_value=True)

    await arq_worker.on_startup({"redis": fake_redis})
    assert fake_redis.set.await_count == 1
    args, kwargs = fake_redis.set.await_args
    assert args[0] == health_module.WORKER_HEARTBEAT_KEY
    assert kwargs["ex"] == health_module.WORKER_HEARTBEAT_TTL_SECONDS

    fake_session = MagicMock()
    fake_session.__enter__ = MagicMock(return_value=fake_session)
    fake_session.__exit__ = MagicMock(return_value=False)

    monkeypatch.setattr(arq_worker, "SessionLocal", MagicMock(return_value=fake_session))
    monkeypatch.setattr(arq_worker, "prune_old_check_results", MagicMock(return_value=7))

    deleted = await arq_worker.prune_check_results_job({"redis": fake_redis})
    assert deleted == 7
