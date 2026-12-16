import pytest
from app.core.config import Settings, settings
from app.main import app
from fastapi.testclient import TestClient


@pytest.fixture
def client():
    """FastAPI TestClient fixture."""
    return TestClient(app)


def test_health_check(client):
    """Verify system health endpoint returns 200 and expected status."""
    response = client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "healthy"
    assert data["version"] == settings.app_version
    assert Settings.model_fields["app_version"].default == "1.0.0"
    assert "app" in data
