import os
import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from app.core.rate_limiter import ConfigurableRateLimiter, RedisRateLimiter
from app.models.check_result import CheckResult
from app.models.monitor import Monitor
from app.models.user import User
from app.models.webhook_outbox import WebhookOutbox
from app.services.incident_service import evaluate_monitor_incidents
from app.services.webhook_service import deliver_outbox_entry, process_pending_outbox
from app.workers import arq_worker
from redis.exceptions import ConnectionError as RedisConnectionError

from tests.conftest import TestingSessionLocal


def _create_monitor_with_webhook(db_session, webhook_url="https://hooks.example.com/alerts"):
    user = User(
        email=f"p1_{uuid.uuid4().hex[:6]}@example.com",
        username=f"p1_{uuid.uuid4().hex[:6]}",
        hashed_password="pw",
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)

    monitor = Monitor(
        user_id=user.id,
        name="Distributed API",
        url="https://api.example.com/health",
        webhook_url=webhook_url,
        interval_seconds=60,
    )
    db_session.add(monitor)
    db_session.commit()
    db_session.refresh(monitor)
    return monitor


def test_incident_creates_transactional_webhook_outbox_and_enqueues_in_worker_mode(
    db_session, monkeypatch
):
    from app.core.config import settings

    monkeypatch.setattr(settings, "scheduler_mode", "worker")
    monitor = _create_monitor_with_webhook(db_session)

    now = datetime.now(UTC)
    for i in range(3):
        c = CheckResult(
            monitor_id=monitor.id,
            status_code=500,
            response_time_ms=80.0,
            is_successful=False,
            checked_at=now - timedelta(minutes=2 - i),
        )
        db_session.add(c)
    db_session.commit()

    with patch("app.services.incident_service.enqueue_outbox_delivery_safely") as mock_enqueue:
        incident = evaluate_monitor_incidents(
            db_session, monitor.id, c, threshold=3, monitor=monitor
        )
        assert incident is not None
        outbox_rows = db_session.query(WebhookOutbox).filter_by(incident_id=incident.id).all()
        assert len(outbox_rows) == 1
        assert outbox_rows[0].status == "pending"
        assert outbox_rows[0].payload_json["event"] == "incident_created"
        mock_enqueue.assert_called_once_with(outbox_rows[0].id)


@pytest.mark.asyncio
async def test_deliver_outbox_entry_success_and_idempotency(db_session):
    monitor = _create_monitor_with_webhook(db_session)
    now = datetime.now(UTC)
    for i in range(3):
        c = CheckResult(
            monitor_id=monitor.id,
            status_code=500,
            response_time_ms=80.0,
            is_successful=False,
            checked_at=now - timedelta(minutes=2 - i),
        )
        db_session.add(c)
    db_session.commit()

    with patch("app.services.incident_service.dispatch_incident_webhook_safely"):
        evaluate_monitor_incidents(db_session, monitor.id, c, threshold=3, monitor=monitor)

    outbox = db_session.query(WebhookOutbox).first()
    assert outbox is not None

    with patch(
        "app.services.webhook_service.send_incident_webhook", new_callable=AsyncMock
    ) as mock_send:
        mock_send.return_value = True
        ok = await deliver_outbox_entry(db_session, outbox.id)
        assert ok is True
        db_session.refresh(outbox)
        assert outbox.status == "delivered"
        assert outbox.attempts == 1
        assert outbox.delivered_at is not None

        # Second run is idempotent and does not re-send
        ok_again = await deliver_outbox_entry(db_session, outbox.id)
        assert ok_again is True
        assert mock_send.call_count == 1


@pytest.mark.asyncio
async def test_deliver_outbox_entry_backoff_and_terminal_failure(db_session):
    monitor = _create_monitor_with_webhook(db_session)
    now = datetime.now(UTC)
    for i in range(3):
        c = CheckResult(
            monitor_id=monitor.id,
            status_code=500,
            response_time_ms=80.0,
            is_successful=False,
            checked_at=now - timedelta(minutes=2 - i),
        )
        db_session.add(c)
    db_session.commit()

    with patch("app.services.incident_service.dispatch_incident_webhook_safely"):
        evaluate_monitor_incidents(db_session, monitor.id, c, threshold=3, monitor=monitor)

    outbox = db_session.query(WebhookOutbox).first()
    outbox.max_attempts = 2
    db_session.commit()

    with patch(
        "app.services.webhook_service.send_incident_webhook", new_callable=AsyncMock
    ) as mock_send:
        mock_send.return_value = False

        # First failure -> remains pending with future next_attempt_at
        assert await deliver_outbox_entry(db_session, outbox.id) is False
        db_session.refresh(outbox)
        assert outbox.status == "pending"
        assert outbox.attempts == 1

        # Second failure reaches max_attempts -> failed
        assert await deliver_outbox_entry(db_session, outbox.id) is False
        db_session.refresh(outbox)
        assert outbox.status == "failed"
        assert outbox.attempts == 2


@pytest.mark.asyncio
async def test_process_pending_outbox_sweeps_due_rows_only(db_session):
    monitor = _create_monitor_with_webhook(db_session)
    now = datetime.now(UTC)
    for i in range(3):
        c = CheckResult(
            monitor_id=monitor.id,
            status_code=500,
            response_time_ms=80.0,
            is_successful=False,
            checked_at=now - timedelta(minutes=2 - i),
        )
        db_session.add(c)
    db_session.commit()

    with patch("app.services.incident_service.dispatch_incident_webhook_safely"):
        evaluate_monitor_incidents(db_session, monitor.id, c, threshold=3, monitor=monitor)

    with patch(
        "app.services.webhook_service.send_incident_webhook", new_callable=AsyncMock
    ) as mock_send:
        mock_send.return_value = True
        processed = await process_pending_outbox(session_factory=TestingSessionLocal)
        assert processed == 1
        assert mock_send.call_count == 1


@pytest.mark.asyncio
async def test_arq_check_monitor_job_locking_and_execution(db_session, monkeypatch):
    monitor = _create_monitor_with_webhook(db_session)
    monkeypatch.setattr(arq_worker, "SessionLocal", TestingSessionLocal)

    fake_redis = MagicMock()
    # First call: lock not acquired -> skipped_locked
    fake_redis.set = AsyncMock(return_value=None)
    res_locked = await arq_worker.check_monitor_job({"redis": fake_redis}, str(monitor.id))
    assert res_locked == "skipped_locked"

    # Second call: lock acquired -> executes existing async run_monitor_check & releases lock
    fake_redis.set = AsyncMock(return_value=True)
    fake_redis.delete = AsyncMock(return_value=1)
    mock_resp = httpx.Response(status_code=200, request=httpx.Request("GET", monitor.url))
    with patch("httpx.AsyncClient.request", new_callable=AsyncMock, return_value=mock_resp):
        res_ok = await arq_worker.check_monitor_job({"redis": fake_redis}, str(monitor.id))
    assert res_ok == "completed"
    fake_redis.delete.assert_awaited_once()


@pytest.mark.asyncio
async def test_arq_enqueue_due_monitors_deduplication(db_session, monkeypatch):
    monitor = _create_monitor_with_webhook(db_session)
    monkeypatch.setattr(arq_worker, "SessionLocal", TestingSessionLocal)

    fake_redis = MagicMock()
    fake_redis.set = AsyncMock(return_value=True)
    fake_redis.exists = AsyncMock(return_value=0)
    fake_redis.enqueue_job = AsyncMock(return_value=MagicMock())

    count = await arq_worker.enqueue_due_monitors({"redis": fake_redis})
    assert count >= 1
    fake_redis.enqueue_job.assert_awaited()
    call_kwargs = fake_redis.enqueue_job.call_args.kwargs
    assert call_kwargs["_job_id"].startswith(f"check:{monitor.id}:")


def test_redis_rate_limiter_and_fallback(monkeypatch):
    from app.core.config import settings

    fake_client = MagicMock()
    fake_client.eval.side_effect = [1, 1, 0]
    limiter = RedisRateLimiter(redis_client=fake_client)
    assert limiter.is_allowed("login:1.2.3.4", max_requests=2, window_seconds=60) is True
    assert limiter.is_allowed("login:1.2.3.4", max_requests=2, window_seconds=60) is True
    assert limiter.is_allowed("login:1.2.3.4", max_requests=2, window_seconds=60) is False

    # ConfigurableRateLimiter falls back to memory if Redis raises ConnectionError
    monkeypatch.setattr(settings, "rate_limit_backend", "redis")
    facade = ConfigurableRateLimiter()
    broken_redis = MagicMock()
    broken_redis.is_allowed.side_effect = RedisConnectionError("redis down")
    facade._redis = broken_redis
    assert facade.is_allowed("login:9.9.9.9", max_requests=2, window_seconds=60) is True


@pytest.mark.asyncio
async def test_lifespan_skips_in_process_scheduler_in_worker_mode():
    from app.main import app, lifespan

    with (
        patch("app.main.settings.scheduler_enabled", True),
        patch("app.main.settings.scheduler_mode", "worker"),
        patch("app.main.AsyncMonitorScheduler") as mock_scheduler_cls,
    ):
        async with lifespan(app):
            mock_scheduler_cls.assert_not_called()


@pytest.mark.skipif(
    not os.getenv("INTEGRATION_DATABASE_URL") or not os.getenv("INTEGRATION_REDIS_URL"),
    reason="Requires live INTEGRATION_DATABASE_URL (PostgreSQL) and INTEGRATION_REDIS_URL",
)
def test_live_postgres_and_redis_integration():
    import redis
    from sqlalchemy import create_engine, text

    pg_engine = create_engine(os.environ["INTEGRATION_DATABASE_URL"])
    with pg_engine.connect() as conn:
        assert conn.execute(text("SELECT 1")).scalar() == 1
        tables = {
            row[0]
            for row in conn.execute(
                text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
            ).fetchall()
        }
        assert {"users", "monitors", "check_results", "incidents", "webhook_outbox"} <= tables
    pg_engine.dispose()

    r_client = redis.Redis.from_url(os.environ["INTEGRATION_REDIS_URL"], decode_responses=True)
    assert r_client.ping() is True
    rl = RedisRateLimiter(redis_client=r_client, key_prefix="ci_test_rl:")
    rl.reset()
    assert rl.is_allowed("ci-ip", max_requests=2, window_seconds=30) is True
    assert rl.is_allowed("ci-ip", max_requests=2, window_seconds=30) is True
    assert rl.is_allowed("ci-ip", max_requests=2, window_seconds=30) is False
    rl.reset()
