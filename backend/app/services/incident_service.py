import uuid
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.check_result import CheckResult
from app.models.incident import Incident, IncidentEvent
from app.models.monitor import Monitor
from app.models.webhook_outbox import WebhookOutbox
from app.schemas.webhook import WebhookPayload
from app.services.webhook_service import (
    dispatch_incident_webhook_safely,
    enqueue_outbox_delivery_safely,
)


def _commit_event_and_outbox(
    db: Session,
    incident: Incident,
    monitor_id: uuid.UUID,
    event_type: str,
    event_description: str,
    now: datetime,
    monitor: Monitor | None = None,
) -> tuple[Monitor | None, WebhookPayload | None, WebhookOutbox | None]:
    """
    Persist an IncidentEvent and, when webhook_url is configured, a WebhookOutbox record
    within the same database transaction before committing.
    """
    event = IncidentEvent(
        incident_id=incident.id,
        event_type=event_type,
        description=event_description,
        created_at=now,
    )
    db.add(event)

    if monitor is None:
        monitor = db.query(Monitor).filter_by(id=monitor_id).first()

    payload: WebhookPayload | None = None
    outbox: WebhookOutbox | None = None

    if monitor and monitor.webhook_url:
        payload = WebhookPayload(
            event=event_type,
            incident_id=incident.id,
            monitor_id=monitor.id,
            monitor_name=monitor.name,
            monitor_url=monitor.url,
            status=incident.status,
            cause=incident.cause,
            started_at=incident.started_at,
            resolved_at=incident.resolved_at,
            description=incident.description,
        )
        outbox = WebhookOutbox(
            incident_id=incident.id,
            monitor_id=monitor.id,
            webhook_url=monitor.webhook_url,
            payload_json=payload.model_dump(mode="json"),
            status="pending",
            attempts=0,
            next_attempt_at=now,
        )
        db.add(outbox)

    db.commit()
    db.refresh(incident)
    if outbox is not None:
        db.refresh(outbox)

    return monitor, payload, outbox


def _trigger_webhook_delivery(
    monitor: Monitor | None,
    payload: WebhookPayload | None,
    outbox: WebhookOutbox | None,
) -> None:
    """Dispatch webhook either via ARQ worker queue or in-process async task."""
    if not (monitor and monitor.webhook_url and payload):
        return

    if settings.scheduler_mode == "worker" and outbox is not None:
        enqueue_outbox_delivery_safely(outbox.id)
    else:
        dispatch_incident_webhook_safely(monitor.webhook_url, payload)


def evaluate_monitor_incidents(
    db: Session,
    monitor_id: uuid.UUID,
    latest_check: CheckResult,
    threshold: int = 3,
    monitor: Monitor | None = None,
) -> Incident | None:
    """
    Evaluate consecutive health checks for a monitor and manage Incident state transitions.
    - If N consecutive checks fail and no active incident exists -> open Incident.
    - If N consecutive checks succeed and an active incident exists -> resolve Incident.
    - Flapping results reset counters without modifying active incident state.
    """
    recent_checks = (
        db.query(CheckResult)
        .filter(CheckResult.monitor_id == monitor_id)
        .order_by(CheckResult.checked_at.desc())
        .limit(threshold)
        .all()
    )

    if len(recent_checks) < threshold:
        return None

    active_incident = (
        db.query(Incident)
        .filter(
            Incident.monitor_id == monitor_id,
            Incident.status.in_(["open", "acknowledged"]),
        )
        .first()
    )

    # Condition 1: Consecutive Failures >= threshold
    if all(not c.is_successful for c in recent_checks):
        if not active_incident:
            now = datetime.now(UTC)
            incident = Incident(
                monitor_id=monitor_id,
                status="open",
                cause="consecutive_failures",
                started_at=now,
                description=f"Monitor failed {threshold} consecutive health checks.",
            )
            db.add(incident)
            db.flush()

            resolved_monitor, payload, outbox = _commit_event_and_outbox(
                db=db,
                incident=incident,
                monitor_id=monitor_id,
                event_type="incident_created",
                event_description=(
                    f"Incident automatically opened after {threshold} consecutive check failures."
                ),
                now=now,
                monitor=monitor,
            )
            _trigger_webhook_delivery(resolved_monitor, payload, outbox)
            return incident
        return active_incident

    # Condition 2: Consecutive Successes >= threshold (Auto-Resolution)
    if all(c.is_successful for c in recent_checks) and active_incident:
        now = datetime.now(UTC)
        active_incident.status = "resolved"
        active_incident.resolved_at = now

        resolved_monitor, payload, outbox = _commit_event_and_outbox(
            db=db,
            incident=active_incident,
            monitor_id=monitor_id,
            event_type="incident_resolved",
            event_description=(
                f"Incident automatically resolved after {threshold} "
                "consecutive successful health checks."
            ),
            now=now,
            monitor=monitor,
        )
        _trigger_webhook_delivery(resolved_monitor, payload, outbox)
        return active_incident

    return active_incident
