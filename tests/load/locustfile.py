"""
API Sentinel — Locust Load Test Suite.

Exercises readiness probes, authentication, monitor listing, incident reads,
and monitor metrics aggregation endpoints under concurrent load.
"""

import os
import uuid

from locust import HttpUser, between, task


class ApiSentinelUser(HttpUser):
    """Simulated authenticated operator polling dashboard & metrics APIs."""

    wait_time = between(1, 3)

    def on_start(self) -> None:
        self.headers: dict[str, str] = {}
        self.monitor_id: str | None = None

        username = os.getenv("LOAD_TEST_USERNAME", f"loadtest_{uuid.uuid4().hex[:10]}")
        password = os.getenv("LOAD_TEST_PASSWORD", "LoadTestPass123!")

        self.client.post(
            "/api/v1/auth/register",
            json={
                "username": username,
                "email": f"{username}@example.com",
                "password": password,
            },
            name="/api/v1/auth/register",
        )

        login_resp = self.client.post(
            "/api/v1/auth/login",
            data={"username": username, "password": password},
            name="/api/v1/auth/login",
        )
        if login_resp.status_code == 200:
            token = login_resp.json().get("access_token")
            if token:
                self.headers = {"Authorization": f"Bearer {token}"}

        if self.headers:
            monitors_resp = self.client.get(
                "/api/v1/monitors/",
                headers=self.headers,
                name="/api/v1/monitors/",
            )
            if monitors_resp.status_code == 200:
                items = monitors_resp.json()
                if isinstance(items, dict):
                    items = items.get("items", [])
                if items:
                    self.monitor_id = items[0].get("id")

    @task(4)
    def list_monitors(self) -> None:
        if not self.headers:
            return
        self.client.get("/api/v1/monitors/", headers=self.headers, name="/api/v1/monitors/")

    @task(3)
    def get_monitor_metrics(self) -> None:
        if not self.headers or not self.monitor_id:
            return
        self.client.get(
            f"/api/v1/monitors/{self.monitor_id}/metrics?window=24h",
            headers=self.headers,
            name="/api/v1/monitors/[id]/metrics",
        )

    @task(2)
    def list_incidents(self) -> None:
        if not self.headers:
            return
        self.client.get("/api/v1/incidents/", headers=self.headers, name="/api/v1/incidents/")

    @task(1)
    def readiness_probe(self) -> None:
        self.client.get("/health/ready", name="/health/ready")
