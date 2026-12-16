"""Tests for Phase 3 authenticated Server-Sent Events (SSE) telemetry stream."""

import json
from datetime import UTC, datetime
from unittest.mock import MagicMock

import pytest
from app.api.v1.endpoints import stream as stream_module
from app.models.check_result import CheckResult
from app.models.incident import Incident
from app.models.monitor import Monitor
from app.models.user import User


def test_stream_events_requires_authentication(client):
    """Verify `/api/v1/stream/events` rejects unauthenticated clients with 401."""
    resp = client.get("/api/v1/stream/events")
    assert resp.status_code == 401


def test_compute_telemetry_cursor_tenant_scoped(db_session):
    """Verify cursor isolates non-admin tenants while admins observe global activity."""
    owner_a = User(username="stream_a", email="stream_a@example.com", hashed_password="x")
    owner_b = User(username="stream_b", email="stream_b@example.com", hashed_password="x")
    admin = User(
        username="stream_admin",
        email="stream_admin@example.com",
        hashed_password="x",
        role="admin",
    )
    db_session.add_all([owner_a, owner_b, admin])
    db_session.commit()
    db_session.refresh(owner_a)
    db_session.refresh(owner_b)
    db_session.refresh(admin)

    mon_b = Monitor(
        user_id=owner_b.id,
        name="Tenant B Service",
        url="https://b.example.com/health",
        http_method="GET",
        expected_status_code=200,
    )
    db_session.add(mon_b)
    db_session.commit()
    db_session.refresh(mon_b)

    db_session.add(
        Incident(
            monitor_id=mon_b.id,
            status="open",
            cause="consecutive_failures",
        )
    )
    db_session.commit()

    cursor_a = stream_module.compute_telemetry_cursor(db_session, owner_a)
    cursor_b = stream_module.compute_telemetry_cursor(db_session, owner_b)
    cursor_admin = stream_module.compute_telemetry_cursor(db_session, admin)

    assert cursor_a["active_monitors"] == 0
    assert cursor_a["active_incidents"] == 0
    assert cursor_b["active_monitors"] == 1
    assert cursor_b["active_incidents"] == 1
    assert cursor_admin["active_monitors"] == 1
    assert cursor_admin["active_incidents"] == 1


@pytest.mark.asyncio
async def test_telemetry_event_generator_emits_connected_and_update(db_session, monkeypatch):
    """Verify SSE generator emits `connected` then `telemetry_update` on state change."""
    user = User(username="sse_owner", email="sse@example.com", hashed_password="x")
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)

    mon = Monitor(
        user_id=user.id,
        name="SSE Monitor",
        url="https://sse.example.com/health",
        http_method="GET",
        expected_status_code=200,
    )
    db_session.add(mon)
    db_session.commit()
    db_session.refresh(mon)

    class _SessionCtx:
        def __enter__(self):
            return db_session

        def __exit__(self, *_args):
            return False

    monkeypatch.setattr(stream_module, "SessionLocal", lambda: _SessionCtx())

    fake_request = MagicMock()

    async def _never_disconnected() -> bool:
        return False

    fake_request.is_disconnected = _never_disconnected

    frames: list[str] = []
    async for chunk in stream_module.telemetry_event_generator(
        request=fake_request,
        user=user,
        poll_interval=0.05,
        max_ticks=2,
    ):
        frames.append(chunk)
        if len(frames) == 1:
            # Record a new check after initial `connected` event
            db_session.add(
                CheckResult(
                    monitor_id=mon.id,
                    status_code=200,
                    response_time_ms=19.5,
                    is_successful=True,
                    checked_at=datetime.now(UTC),
                )
            )
            db_session.commit()

    assert len(frames) == 2
    assert frames[0].startswith("event: connected\n")
    assert frames[1].startswith("event: telemetry_update\n")

    payload = json.loads(frames[1].split("data: ", 1)[1].strip())
    assert payload["active_monitors"] == 1
