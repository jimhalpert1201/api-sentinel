"""
API Sentinel — Liveness, Readiness & Worker Heartbeat Diagnostics.

Provides dependency health probes (`SELECT 1`, Redis PING, ARQ worker heartbeat,
queue depth, and webhook outbox backlog) for orchestration and observability.
"""

import logging
from datetime import UTC, datetime
from typing import Any

import redis.asyncio as aioredis
from sqlalchemy import func, text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.webhook_outbox import WebhookOutbox

logger = logging.getLogger(__name__)

WORKER_HEARTBEAT_KEY = "arq:worker_heartbeat"
WORKER_HEARTBEAT_TTL_SECONDS = 45
ARQ_DEFAULT_QUEUE_KEY = "arq:queue"


async def publish_worker_heartbeat(redis_client: Any = None) -> bool:
    """Write or refresh the ARQ worker heartbeat key in Redis with a short TTL."""
    owns_client = redis_client is None
    client = redis_client or aioredis.from_url(settings.redis_url, decode_responses=True)
    try:
        now_iso = datetime.now(UTC).isoformat()
        await client.set(WORKER_HEARTBEAT_KEY, now_iso, ex=WORKER_HEARTBEAT_TTL_SECONDS)
        return True
    except Exception:
        logger.warning("Failed to publish worker heartbeat", exc_info=True)
        return False
    finally:
        if owns_client:
            await client.aclose()


def check_database_health(db: Session) -> dict[str, Any]:
    """Verify relational database connectivity with a lightweight `SELECT 1`."""
    try:
        db.execute(text("SELECT 1"))
        return {"status": "ok"}
    except Exception as exc:
        logger.warning("Readiness DB probe failed: %s", exc)
        return {"status": "error", "detail": str(exc)}


def get_outbox_backlog(db: Session) -> dict[str, int]:
    """Summarize pending, retrying, and permanently failed webhook outbox counts."""
    rows = (
        db.query(WebhookOutbox.status, func.count(WebhookOutbox.id))
        .group_by(WebhookOutbox.status)
        .all()
    )
    counts = {status_name: int(total) for status_name, total in rows}
    return {
        "pending": counts.get("pending", 0),
        "retrying": counts.get("retrying", 0),
        "failed": counts.get("failed", 0),
    }


async def check_redis_and_worker(redis_url: str | None = None) -> dict[str, Any]:
    """Probe Redis reachability, ARQ queue depth, and worker heartbeat freshness."""
    target_url = redis_url or settings.redis_url
    client = aioredis.from_url(target_url, decode_responses=True, socket_connect_timeout=2.0)
    try:
        await client.ping()
        heartbeat = await client.get(WORKER_HEARTBEAT_KEY)
        queue_depth = await client.llen(ARQ_DEFAULT_QUEUE_KEY)
        return {
            "status": "ok",
            "queue_depth": int(queue_depth or 0),
            "worker_alive": heartbeat is not None,
            "last_heartbeat": heartbeat.decode() if isinstance(heartbeat, bytes) else heartbeat,
        }
    except Exception as exc:
        logger.warning("Readiness Redis probe failed: %s", exc)
        return {
            "status": "error",
            "detail": str(exc),
            "queue_depth": None,
            "worker_alive": False,
            "last_heartbeat": None,
        }
    finally:
        await client.aclose()


async def build_readiness_report(db: Session) -> tuple[bool, dict[str, Any]]:
    """
    Evaluate all required runtime dependencies and build a readiness report.

    Returns `(is_ready, payload)`. Returns `is_ready=False` when the database or a
    required Redis dependency (`scheduler_mode == "worker"` or Redis rate limit)
    is unreachable.
    """
    db_check = check_database_health(db)
    db_ok = db_check["status"] == "ok"

    outbox_info: dict[str, Any]
    if db_ok:
        try:
            outbox_info = {"status": "ok", **get_outbox_backlog(db)}
        except Exception as exc:
            outbox_info = {"status": "error", "detail": str(exc)}
    else:
        outbox_info = {"status": "unknown"}

    redis_required = settings.scheduler_mode == "worker" or settings.rate_limit_backend == "redis"
    redis_info: dict[str, Any]
    worker_info: dict[str, Any]
    redis_ok = True

    if redis_required:
        redis_probe = await check_redis_and_worker()
        redis_ok = redis_probe["status"] == "ok"
        redis_info = {
            "status": redis_probe["status"],
            **({"detail": redis_probe["detail"]} if "detail" in redis_probe else {}),
        }
        worker_info = {
            "mode": settings.scheduler_mode,
            "status": "ok" if redis_probe.get("worker_alive") else "stale",
            "alive": bool(redis_probe.get("worker_alive")),
            "queue_depth": redis_probe.get("queue_depth"),
            "last_heartbeat": redis_probe.get("last_heartbeat"),
        }
    else:
        redis_info = {"status": "not_required"}
        worker_info = {
            "mode": settings.scheduler_mode,
            "status": "ok" if settings.scheduler_mode == "in_process" else "disabled",
            "alive": settings.scheduler_mode == "in_process",
        }

    is_ready = db_ok and redis_ok
    payload = {
        "status": "ready" if is_ready else "degraded",
        "app": settings.app_name,
        "version": settings.app_version,
        "checks": {
            "database": db_check,
            "redis": redis_info,
            "worker": worker_info,
            "outbox": outbox_info,
        },
    }
    return is_ready, payload
