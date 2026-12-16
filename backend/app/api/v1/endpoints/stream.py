"""
API Sentinel — Server-Sent Events (SSE) Stream Endpoint.

Streams lightweight telemetry invalidation notifications (`connected`,
`telemetry_update`, and keepalive comments) whenever monitor checks or incident
states change, allowing the React dashboard to stay synchronized in near real-time
without leaking cross-tenant data or holding long-lived DB connections.
"""

import asyncio
import json
import logging
from collections.abc import AsyncGenerator
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.auth.dependencies import get_current_user
from app.core.database import SessionLocal
from app.models.check_result import CheckResult
from app.models.incident import Incident
from app.models.monitor import Monitor
from app.models.user import User

logger = logging.getLogger(__name__)

router = APIRouter()


def compute_telemetry_cursor(db: Session, user: User) -> dict[str, str | int | None]:
    """Compute a tenant-scoped telemetry cursor using indexed aggregate queries."""
    monitor_query = db.query(func.count(Monitor.id)).filter(Monitor.is_active.is_(True))
    check_query = db.query(func.max(CheckResult.checked_at)).join(
        Monitor, CheckResult.monitor_id == Monitor.id
    )
    incident_ts_expr = func.coalesce(
        Incident.resolved_at,
        Incident.acknowledged_at,
        Incident.started_at,
    )
    incident_query = (
        db.query(func.max(incident_ts_expr), func.count(Incident.id))
        .join(Monitor, Incident.monitor_id == Monitor.id)
        .filter(Incident.status != "resolved")
    )
    latest_incident_query = db.query(func.max(incident_ts_expr)).join(
        Monitor, Incident.monitor_id == Monitor.id
    )

    if user.role != "admin":
        monitor_query = monitor_query.filter(Monitor.user_id == user.id)
        check_query = check_query.filter(Monitor.user_id == user.id)
        incident_query = incident_query.filter(Monitor.user_id == user.id)
        latest_incident_query = latest_incident_query.filter(Monitor.user_id == user.id)

    active_monitors = int(monitor_query.scalar() or 0)
    latest_check = check_query.scalar()
    latest_incident = latest_incident_query.scalar()
    _, active_incidents = incident_query.one()

    cursor = "|".join(
        [
            latest_check.isoformat() if latest_check else "none",
            latest_incident.isoformat() if latest_incident else "none",
            str(active_monitors),
            str(int(active_incidents or 0)),
        ]
    )
    return {
        "cursor": cursor,
        "active_monitors": active_monitors,
        "active_incidents": int(active_incidents or 0),
        "timestamp": datetime.now(UTC).isoformat(),
    }


async def telemetry_event_generator(
    request: Request,
    user: User,
    *,
    poll_interval: float = 3.0,
    max_ticks: int | None = None,
) -> AsyncGenerator[str]:
    """Yield SSE frames when tenant telemetry state changes or keepalive elapses."""
    with SessionLocal() as db:
        snapshot = compute_telemetry_cursor(db, user)

    last_cursor = snapshot["cursor"]
    yield f"event: connected\ndata: {json.dumps(snapshot)}\n\n"

    ticks = 0
    ticks_since_keepalive = 0
    keepalive_every = max(1, round(15.0 / poll_interval))

    while max_ticks is None or ticks < max_ticks:
        if await request.is_disconnected():
            break

        await asyncio.sleep(poll_interval)
        ticks += 1
        ticks_since_keepalive += 1

        if await request.is_disconnected():
            break

        with SessionLocal() as db:
            current = compute_telemetry_cursor(db, user)

        if current["cursor"] != last_cursor:
            last_cursor = current["cursor"]
            ticks_since_keepalive = 0
            yield f"event: telemetry_update\ndata: {json.dumps(current)}\n\n"
        elif ticks_since_keepalive >= keepalive_every:
            ticks_since_keepalive = 0
            yield ": keepalive\n\n"


@router.get("/events")
async def stream_telemetry_events(
    request: Request,
    poll_interval: float = Query(default=3.0, ge=0.1, le=30.0),
    max_ticks: int | None = Query(default=None, ge=1, le=50),
    current_user: User = Depends(get_current_user),
):
    """Stream tenant-scoped Server-Sent Events (SSE) for live dashboard updates."""
    return StreamingResponse(
        telemetry_event_generator(
            request=request,
            user=current_user,
            poll_interval=poll_interval,
            max_ticks=max_ticks,
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
