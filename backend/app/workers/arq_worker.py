"""
Distributed ARQ worker and scheduler for API Sentinel.

Reuses existing async HTTP health probe and webhook delivery services natively
on ARQ's asyncio worker event loop, backed by Redis locks and the WebhookOutbox table.

Run with:
    arq app.workers.arq_worker.WorkerSettings
"""

import logging
import uuid
from datetime import UTC, datetime
from typing import ClassVar

from arq import cron
from arq.connections import RedisSettings

from app.core.config import settings
from app.core.database import SessionLocal
from app.core.health import publish_worker_heartbeat
from app.core.logging import configure_logging
from app.models.monitor import Monitor
from app.services.check_service import run_monitor_check
from app.services.metrics_service import prune_old_check_results
from app.services.webhook_service import deliver_outbox_entry, process_pending_outbox
from app.workers.scheduler import get_monitors_due_for_check

logger = logging.getLogger(__name__)


async def check_monitor_job(ctx: dict, monitor_id_str: str) -> str:
    """
    Execute a single monitor health check with a per-monitor Redis lock
    to prevent overlapping checks across workers.
    """
    redis_conn = ctx["redis"]
    lock_key = f"arq:monitor_lock:{monitor_id_str}"
    acquired = await redis_conn.set(lock_key, "1", nx=True, ex=120)
    if not acquired:
        logger.info("Skipping overlapping check for monitor %s (lock held)", monitor_id_str)
        return "skipped_locked"

    try:
        monitor_id = uuid.UUID(monitor_id_str)
        with SessionLocal() as db:
            monitor = db.query(Monitor).filter_by(id=monitor_id).first()
            if not monitor or not monitor.is_active:
                return "skipped_inactive"
            await run_monitor_check(db=db, monitor=monitor)
        return "completed"
    finally:
        await redis_conn.delete(lock_key)


async def deliver_outbox_job(ctx: dict, outbox_id_str: str) -> str:
    """
    Deliver a WebhookOutbox entry idempotently under a short Redis lock.
    """
    redis_conn = ctx["redis"]
    lock_key = f"arq:outbox_lock:{outbox_id_str}"
    acquired = await redis_conn.set(lock_key, "1", nx=True, ex=60)
    if not acquired:
        return "skipped_locked"

    try:
        outbox_id = uuid.UUID(outbox_id_str)
        with SessionLocal() as db:
            delivered = await deliver_outbox_entry(db=db, outbox_id=outbox_id)
        return "delivered" if delivered else "retrying_or_failed"
    finally:
        await redis_conn.delete(lock_key)


async def on_startup(ctx: dict) -> None:
    """Initialize structured worker logging and publish initial worker heartbeat."""
    configure_logging(log_format=settings.log_format, log_level=settings.log_level)
    await publish_worker_heartbeat(ctx["redis"])


async def enqueue_due_monitors(ctx: dict) -> int:
    """
    Leader-locked cron pass that finds due active monitors and enqueues
    deduplicated ARQ probe jobs.
    """
    redis_conn = ctx["redis"]
    await publish_worker_heartbeat(redis_conn)
    leader_ttl = max(1, settings.scheduler_interval_seconds - 1)
    is_leader = await redis_conn.set("arq:scheduler_leader", "1", nx=True, ex=leader_ttl)
    if not is_leader:
        return 0

    now = datetime.now(UTC)
    bucket = int(now.timestamp() // max(1, settings.scheduler_interval_seconds))
    with SessionLocal() as db:
        due_monitors = get_monitors_due_for_check(db, now)
        due_ids = [str(m.id) for m in due_monitors]

    enqueued = 0
    for monitor_id_str in due_ids:
        # Skip if a probe for this monitor is currently executing
        if await redis_conn.exists(f"arq:monitor_lock:{monitor_id_str}"):
            continue
        job = await redis_conn.enqueue_job(
            "check_monitor_job",
            monitor_id_str,
            _job_id=f"check:{monitor_id_str}:{bucket}",
        )
        if job is not None:
            enqueued += 1

    return enqueued


async def sweep_webhook_outbox(ctx: dict) -> int:
    """
    Leader-locked cron pass that sweeps any due pending WebhookOutbox records
    (handles retries and any alerts created while Redis enqueue was unavailable).
    """
    redis_conn = ctx["redis"]
    await publish_worker_heartbeat(redis_conn)
    is_leader = await redis_conn.set("arq:outbox_sweep_leader", "1", nx=True, ex=9)
    if not is_leader:
        return 0

    return await process_pending_outbox(session_factory=SessionLocal)


async def prune_check_results_job(ctx: dict) -> int:
    """Leader-locked hourly cron job pruning expired `check_results` rows."""
    redis_conn = ctx["redis"]
    is_leader = await redis_conn.set("arq:retention_prune_leader", "1", nx=True, ex=300)
    if not is_leader:
        return 0

    with SessionLocal() as db:
        deleted = prune_old_check_results(db, retention_days=settings.check_retention_days)
    if deleted > 0:
        logger.info(
            "Pruned %d check_results older than %d days",
            deleted,
            settings.check_retention_days,
        )
    return deleted


class WorkerSettings:
    """ARQ worker configuration."""

    redis_settings = RedisSettings.from_dsn(settings.redis_url)
    on_startup = on_startup
    functions: ClassVar[list] = [check_monitor_job, deliver_outbox_job]
    cron_jobs: ClassVar[list] = [
        cron(
            enqueue_due_monitors,
            second={0, 10, 20, 30, 40, 50},
            run_at_startup=True,
        ),
        cron(
            sweep_webhook_outbox,
            second={5, 15, 25, 35, 45, 55},
            run_at_startup=True,
        ),
        cron(
            prune_check_results_job,
            minute=15,
            second=0,
        ),
    ]
    max_jobs = 20
    job_timeout = 120
