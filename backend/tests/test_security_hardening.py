import uuid
from datetime import UTC, datetime
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from app.core.config import Settings
from app.core.network import SSRFError, is_disallowed_ip, validate_outbound_url
from app.core.rate_limiter import InMemoryRateLimiter, auth_rate_limiter
from app.schemas.webhook import WebhookPayload
from app.services.check_service import execute_http_probe
from app.services.webhook_service import send_incident_webhook
from fastapi.testclient import TestClient


@pytest.fixture(autouse=True)
def reset_auth_limiter():
    auth_rate_limiter.reset()
    yield
    auth_rate_limiter.reset()


@pytest.mark.parametrize(
    "ip",
    [
        "127.0.0.1",
        "10.0.0.1",
        "172.16.0.1",
        "192.168.1.10",
        "169.254.169.254",
        "0.0.0.0",
        "::1",
        "::ffff:127.0.0.1",
        "::ffff:169.254.169.254",
        "fe80::1",
        "fc00::1",
    ],
)
def test_is_disallowed_ip_blocks_internal_ranges(ip: str):
    assert is_disallowed_ip(ip) is True


def test_is_disallowed_ip_allows_public_ips():
    assert is_disallowed_ip("8.8.8.8") is False
    assert is_disallowed_ip("1.1.1.1") is False


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "url",
    [
        "http://localhost:8000/health",
        "http://127.0.0.1:8000/health",
        "http://169.254.169.254/latest/meta-data/",
        "http://[::1]:8000/",
        "http://[::ffff:127.0.0.1]/",
        "http://metadata.google.internal/computeMetadata/v1/",
    ],
)
async def test_validate_outbound_url_blocks_literal_internal_targets(url: str):
    with pytest.raises(SSRFError):
        await validate_outbound_url(url, allow_private=False)


@pytest.mark.asyncio
async def test_validate_outbound_url_blocks_dns_resolving_to_private_ip():
    fake_addr_info = [(2, 1, 6, "", ("10.20.30.40", 0))]
    with patch("socket.getaddrinfo", return_value=fake_addr_info):
        with pytest.raises(SSRFError, match=r"10\.20\.30\.40"):
            await validate_outbound_url(
                "https://internal-alias.example.com/hook", allow_private=False
            )


@pytest.mark.asyncio
async def test_execute_http_probe_blocks_ssrf_without_retry():
    with patch("httpx.AsyncClient.request", new_callable=AsyncMock) as mock_request:
        result = await execute_http_probe(
            url="http://169.254.169.254/latest/meta-data/",
            method="GET",
        )
        assert result.is_successful is False
        assert "Blocked outbound target" in (result.error_message or "")
        mock_request.assert_not_called()


@pytest.mark.asyncio
async def test_execute_http_probe_blocks_redirect_to_internal_target():
    redirect_resp = httpx.Response(
        status_code=302,
        headers={"Location": "http://127.0.0.1:8000/admin"},
        request=httpx.Request("GET", "https://8.8.8.8/redirect"),
    )
    with patch("httpx.AsyncClient.request", new_callable=AsyncMock) as mock_request:
        mock_request.return_value = redirect_resp
        result = await execute_http_probe(
            url="https://8.8.8.8/redirect",
            method="GET",
        )
        assert result.is_successful is False
        assert "Blocked outbound target" in (result.error_message or "")
        assert mock_request.call_count == 1


@pytest.mark.asyncio
async def test_send_incident_webhook_blocks_ssrf_without_retry():
    payload = WebhookPayload(
        event="incident_created",
        incident_id=uuid.uuid4(),
        monitor_id=uuid.uuid4(),
        monitor_name="Test",
        monitor_url="https://api.example.com",
        status="open",
        cause="downtime",
        started_at=datetime.now(UTC),
        resolved_at=None,
        description="down",
    )
    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
        ok = await send_incident_webhook("http://127.0.0.1:9000/webhook", payload)
        assert ok is False
        mock_post.assert_not_called()


def test_create_monitor_rejects_ssrf_urls(client: TestClient, db_session):
    from app.auth.dependencies import get_current_user
    from app.main import app
    from app.models.user import User

    user = User(email="ssrf@example.com", username="ssrfuser", hashed_password="pw")
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)
    app.dependency_overrides[get_current_user] = lambda: user

    res1 = client.post(
        "/api/v1/monitors",
        json={"name": "Local Probe", "url": "http://127.0.0.1:8000/health"},
    )
    assert res1.status_code == 422

    res2 = client.post(
        "/api/v1/monitors",
        json={
            "name": "Local Webhook",
            "url": "https://api.example.com/health",
            "webhook_url": "http://169.254.169.254/latest/meta-data",
        },
    )
    assert res2.status_code == 422


def test_validate_security_settings_rejects_placeholder_or_short_secret():
    with pytest.raises(RuntimeError, match="insecure JWT_SECRET_KEY"):
        Settings(
            debug=False,
            jwt_secret_key="CHANGE_ME_TO_A_RANDOM_SECRET_KEY_WITH_AT_LEAST_32_BYTES",
        ).validate_security_settings()

    with pytest.raises(RuntimeError, match="insecure JWT_SECRET_KEY"):
        Settings(debug=False, jwt_secret_key="too-short").validate_security_settings()

    # Valid production secret passes
    Settings(
        debug=False,
        jwt_secret_key="a-very-strong-random-production-secret-32chars",
    ).validate_security_settings()

    # Debug mode allows local placeholder
    Settings(
        debug=True,
        jwt_secret_key="short",
    ).validate_security_settings()


def test_rate_limiter_evicts_when_at_capacity():
    limiter = InMemoryRateLimiter(max_keys=3)
    assert limiter.is_allowed("ip-1", max_requests=2, window_seconds=60) is True
    assert limiter.is_allowed("ip-2", max_requests=2, window_seconds=60) is True
    assert limiter.is_allowed("ip-3", max_requests=2, window_seconds=60) is True
    assert limiter.is_allowed("ip-4", max_requests=2, window_seconds=60) is True
    assert len(limiter._records) <= 3


def test_register_and_refresh_rate_limiting(client: TestClient):
    for i in range(5):
        client.post(
            "/api/v1/auth/register",
            json={
                "email": f"rl{i}@example.com",
                "username": f"rluser{i}",
                "password": "Password123!",
            },
        )
    blocked_register = client.post(
        "/api/v1/auth/register",
        json={
            "email": "rl5@example.com",
            "username": "rluser5",
            "password": "Password123!",
        },
    )
    assert blocked_register.status_code == 429


def test_rate_limit_proxy_header_trust(client: TestClient, monkeypatch):
    from app.core.config import settings

    # When trust_proxy_headers=False, X-Forwarded-For is ignored
    monkeypatch.setattr(settings, "trust_proxy_headers", False)
    for i in range(5):
        client.post(
            "/api/v1/auth/login",
            json={"email": "nobody@example.com", "password": "WrongPassword1!"},
            headers={"X-Forwarded-For": f"203.0.113.{i + 1}"},
        )
    res_untrusted = client.post(
        "/api/v1/auth/login",
        json={"email": "nobody@example.com", "password": "WrongPassword1!"},
        headers={"X-Forwarded-For": "203.0.113.99"},
    )
    assert res_untrusted.status_code == 429

    # When trust_proxy_headers=True, distinct X-Forwarded-For IPs are isolated
    auth_rate_limiter.reset()
    monkeypatch.setattr(settings, "trust_proxy_headers", True)
    for i in range(5):
        res = client.post(
            "/api/v1/auth/login",
            json={"email": "nobody@example.com", "password": "WrongPassword1!"},
            headers={"X-Forwarded-For": f"203.0.113.{i + 1}"},
        )
        assert res.status_code == 401
    res_other_ip = client.post(
        "/api/v1/auth/login",
        json={"email": "nobody@example.com", "password": "WrongPassword1!"},
        headers={"X-Forwarded-For": "203.0.113.99"},
    )
    assert res_other_ip.status_code == 401
