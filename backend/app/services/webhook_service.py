import asyncio
import logging
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import SessionLocal
from app.core.network import SSRFError, validate_outbound_url
from app.core.telemetry import webhook_deliveries_total
from app.models.webhook_outbox import WebhookOutbox
from app.schemas.webhook import WebhookPayload

logger = logging.getLogger(__name__)

# Keep strong references to background tasks to prevent premature garbage collection (RUF006)
_background_tasks: set[asyncio.Task] = set()


async def _perform_webhook_post(webhook_url: str, payload_data: dict) -> httpx.Response:
    """Send single HTTP POST request to webhook destination with SSRF checks and no redirects."""
    await validate_outbound_url(webhook_url, allow_private=settings.allow_private_targets)
    async with httpx.AsyncClient(timeout=5.0, follow_redirects=False) as client:
        return await client.post(webhook_url, json=payload_data)


async def send_incident_webhook(webhook_url: str, payload: WebhookPayload) -> bool:
    """
    Send an incident webhook notification with resilience against transient failures.
    - Times out after 5.0 seconds.
    - Retries once on 5xx server errors or network disconnects with 2.0s backoff.
    - Never raises exceptions to the caller; failures are safely logged.
    """
    payload_data = payload.model_dump(mode="json")
    max_attempts = 2

    for attempt in range(1, max_attempts + 1):
        try:
            response = await _perform_webhook_post(webhook_url, payload_data)
            if response.status_code < 400:
                logger.info(
                    "Webhook successfully delivered to %s for incident %s",
                    webhook_url,
                    payload.incident_id,
                )
                return True

            if 400 <= response.status_code < 500:
                logger.warning(
                    "Webhook target %s returned client error %d. Not retrying.",
                    webhook_url,
                    response.status_code,
                )
                return False

            logger.warning(
                "Webhook target %s returned server error %d (attempt %d/%d).",
                webhook_url,
                response.status_code,
                attempt,
                max_attempts,
            )

        except SSRFError as exc:
            logger.warning(
                "Blocked outbound webhook to %s due to SSRF policy: %s",
                webhook_url,
                str(exc),
            )
            return False

        except (httpx.TimeoutException, httpx.NetworkError, Exception) as exc:
            logger.warning(
                "Webhook delivery attempt %d/%d to %s failed: %s",
                attempt,
                max_attempts,
                webhook_url,
                str(exc),
            )

        if attempt < max_attempts:
            await asyncio.sleep(2.0)

    logger.error(
        "Failed to deliver webhook to %s after %d attempts for incident %s",
        webhook_url,
        max_attempts,
        payload.incident_id,
    )
    return False


async def deliver_outbox_entry(db: Session, outbox_id: uuid.UUID) -> bool:
    """
    Deliver a persisted WebhookOutbox entry idempotently and update its state.
    """
    entry = db.query(WebhookOutbox).filter_by(id=outbox_id).first()
    if not entry or entry.status == "delivered":
        return True
    if entry.status == "failed":
        return False

    payload = WebhookPayload.model_validate(entry.payload_json)
    success = await send_incident_webhook(entry.webhook_url, payload)
    now = datetime.now(UTC)
    entry.attempts += 1
    entry.updated_at = now

    if success:
        entry.status = "delivered"
        entry.delivered_at = now
        entry.last_error = None
        webhook_deliveries_total.labels(outcome="delivered").inc()
    else:
        if entry.attempts >= entry.max_attempts:
            entry.status = "failed"
            entry.last_error = f"Webhook delivery failed after {entry.attempts} attempts"
            webhook_deliveries_total.labels(outcome="failed").inc()
        else:
            backoff_seconds = min(300, (2**entry.attempts) * 5)
            entry.status = "pending"
            entry.next_attempt_at = now + timedelta(seconds=backoff_seconds)
            entry.last_error = f"Attempt {entry.attempts} failed; retrying after {backoff_seconds}s"
            webhook_deliveries_total.labels(outcome="retrying").inc()

    db.commit()
    return success


async def process_pending_outbox(
    session_factory: Callable[[], Session] = SessionLocal,
    batch_size: int = 25,
) -> int:
    """
    Sweep due pending WebhookOutbox records and attempt delivery.
    Returns the number of outbox records processed.
    """
    now = datetime.now(UTC)
    with session_factory() as db:
        due_entries = (
            db.query(WebhookOutbox)
            .filter(
                WebhookOutbox.status == "pending",
                WebhookOutbox.next_attempt_at <= now,
            )
            .order_by(WebhookOutbox.next_attempt_at.asc())
            .limit(batch_size)
            .all()
        )
        outbox_ids = [entry.id for entry in due_entries]

    for outbox_id in outbox_ids:
        with session_factory() as db:
            await deliver_outbox_entry(db, outbox_id)

    return len(outbox_ids)


async def _deliver_with_session(
    webhook_url: str,
    payload: WebhookPayload,
    outbox_id: uuid.UUID | None = None,
) -> None:
    """In-process delivery helper that updates the outbox row when present."""
    if outbox_id is not None:
        with SessionLocal() as db:
            await deliver_outbox_entry(db, outbox_id)
        return
    await send_incident_webhook(webhook_url, payload)


def dispatch_incident_webhook_safely(
    webhook_url: str | None,
    payload: WebhookPayload,
    outbox_id: uuid.UUID | None = None,
) -> None:
    """
    Safely schedule an asynchronous webhook dispatch task.
    Gracefully handles environments without an active event loop (e.g. sync unit tests).
    """
    if not webhook_url:
        return

    try:
        loop = asyncio.get_running_loop()
        coro = (
            _deliver_with_session(webhook_url, payload, outbox_id=outbox_id)
            if outbox_id is not None
            else send_incident_webhook(webhook_url, payload)
        )
        task = loop.create_task(coro)
        _background_tasks.add(task)
        task.add_done_callback(_background_tasks.discard)
    except RuntimeError:
        logger.debug("No active event loop to schedule webhook dispatch.")


async def _enqueue_outbox_to_arq(outbox_id: uuid.UUID) -> None:
    """Best-effort enqueue of an outbox delivery job onto Redis/ARQ."""
    from arq import create_pool
    from arq.connections import RedisSettings

    try:
        pool = await create_pool(RedisSettings.from_dsn(settings.redis_url))
        try:
            await pool.enqueue_job(
                "deliver_outbox_job",
                str(outbox_id),
                _job_id=f"outbox:{outbox_id}",
            )
        finally:
            await pool.aclose()
    except Exception as exc:
        logger.warning(
            "Could not enqueue outbox %s to ARQ (periodic sweep will retry): %s",
            outbox_id,
            exc,
        )


def enqueue_outbox_delivery_safely(outbox_id: uuid.UUID) -> None:
    """Schedule ARQ enqueue from sync service code when an event loop is running."""
    try:
        loop = asyncio.get_running_loop()
        task = loop.create_task(_enqueue_outbox_to_arq(outbox_id))
        _background_tasks.add(task)
        task.add_done_callback(_background_tasks.discard)
    except RuntimeError:
        logger.debug("No active event loop to enqueue outbox %s; sweep will deliver.", outbox_id)
