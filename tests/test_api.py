import asyncio

from fastapi.testclient import TestClient

from stacksentry.api import create_app
from stacksentry.storage import Storage


def client_for(tmp_path):
    store = Storage(tmp_path / "api.db")
    app = create_app(store, api_key="test-api-key-that-is-long-enough")
    return TestClient(app), store


def test_api_rejects_missing_and_invalid_keys(tmp_path):
    client, _ = client_for(tmp_path)

    assert client.get("/api/v1/monitors").status_code == 401
    assert client.get(
        "/api/v1/monitors", headers={"X-API-Key": "wrong"}
    ).status_code == 401


def test_api_creates_lists_checks_and_deletes_monitor(tmp_path):
    client, _ = client_for(tmp_path)
    headers = {"X-API-Key": "test-api-key-that-is-long-enough"}

    response = client.post(
        "/api/v1/monitors",
        headers=headers,
        json={
            "name": "homepage",
            "url": "https://example.com",
            "interval_seconds": 60,
            "expected_status_codes": [200, 204],
        },
    )
    assert response.status_code == 201
    monitor = response.json()
    monitor_id = monitor["id"]
    assert monitor["name"] == "homepage"
    assert monitor["expected_status_codes"] == [200, 204]

    listed = client.get("/api/v1/monitors", headers=headers)
    assert listed.status_code == 200
    assert len(listed.json()) == 1

    detail = client.get(f"/api/v1/monitors/{monitor_id}", headers=headers)
    assert detail.status_code == 200
    assert detail.json()["url"] == "https://example.com"

    deleted = client.delete(f"/api/v1/monitors/{monitor_id}", headers=headers)
    assert deleted.status_code == 204
    assert client.get(
        f"/api/v1/monitors/{monitor_id}", headers=headers
    ).status_code == 404


def test_api_validates_monitor_urls_and_status_codes(tmp_path):
    client, _ = client_for(tmp_path)
    headers = {"X-API-Key": "test-api-key-that-is-long-enough"}

    unsafe = client.post(
        "/api/v1/monitors",
        headers=headers,
        json={"name": "local", "url": "http://127.0.0.1"},
    )
    assert unsafe.status_code == 422

    invalid_status = client.post(
        "/api/v1/monitors",
        headers=headers,
        json={
            "name": "bad-status",
            "url": "https://example.com",
            "expected_status_codes": [99],
        },
    )
    assert invalid_status.status_code == 422


def test_api_returns_not_found_for_unknown_monitor(tmp_path):
    client, _ = client_for(tmp_path)
    headers = {"X-API-Key": "test-api-key-that-is-long-enough"}

    assert client.get("/api/v1/monitors/999", headers=headers).status_code == 404
    assert client.post("/api/v1/monitors/999/check", headers=headers).status_code == 404


def test_api_fails_closed_when_key_is_not_configured(tmp_path):
    app = create_app(Storage(tmp_path / "no-key.db"), api_key="")
    response = TestClient(app).get("/api/v1/monitors")
    assert response.status_code == 503



def test_heartbeat_monitor_accepts_ping_and_returns_healthy_check(tmp_path):
    store = Storage(tmp_path / "heartbeat.db")
    client = TestClient(create_app(store, api_key="test-api-key"))
    headers = {"X-API-Key": "test-api-key"}

    created = client.post(
        "/api/v1/monitors",
        headers=headers,
        json={
            "name": "nightly-backup",
            "monitor_type": "heartbeat",
            "interval_seconds": 60,
            "heartbeat_timeout_seconds": 120,
        },
    )
    assert created.status_code == 201
    monitor_id = created.json()["id"]

    ping = client.post(f"/api/v1/monitors/{monitor_id}/heartbeat", headers=headers)
    assert ping.status_code == 200

    checked = client.post(f"/api/v1/monitors/{monitor_id}/check", headers=headers)
    assert checked.status_code == 200
    assert checked.json()["success"] is True

def test_public_status_page_is_read_only_and_limits_monitor_data(tmp_path):
    store = Storage(tmp_path / "status.db")
    client = TestClient(create_app(store, api_key="private-key"))
    headers = {"X-API-Key": "private-key"}
    selected = client.post("/api/v1/monitors", headers=headers, json={
        "name": "public-home", "url": "https://example.com"
    }).json()
    client.post("/api/v1/monitors", headers=headers, json={
        "name": "internal-api", "url": "https://internal.example"
    })
    created = client.post("/api/v1/status-pages", headers=headers, json={
        "title": "Service status", "slug": "service-status",
        "description": "Current service health.", "monitor_ids": [selected["id"]],
    })
    assert created.status_code == 201
    assert client.get("/api/v1/status-pages").status_code == 401
    public = client.get("/status/service-status")
    assert public.status_code == 200
    data = public.json()
    assert data["title"] == "Service status"
    assert [row["name"] for row in data["monitors"]] == ["public-home"]
    assert "url" not in data["monitors"][0]
    deleted = client.delete(
        f"/api/v1/status-pages/{created.json()['id']}", headers=headers
    )
    assert deleted.status_code == 204
    assert client.get("/status/service-status").status_code == 404


def test_status_page_validates_slug_and_monitor_ids(tmp_path):
    client, _ = client_for(tmp_path)
    headers = {"X-API-Key": "test-api-key-that-is-long-enough"}
    assert client.post("/api/v1/status-pages", headers=headers, json={
        "title": "Status", "slug": "not valid", "monitor_ids": [1]
    }).status_code == 422
    assert client.post("/api/v1/status-pages", headers=headers, json={
        "title": "Status", "slug": "status-page", "monitor_ids": [999]
    }).status_code == 422




def test_health_endpoint_does_not_require_api_key(tmp_path):
    client, _ = client_for(tmp_path)

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": "0.9.0"}



async def test_container_lifespan_starts_and_stops_scheduler(tmp_path, monkeypatch):
    started = asyncio.Event()
    stopped = asyncio.Event()

    async def fake_run_forever(self):
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            stopped.set()

    monkeypatch.setenv("STACKSENTRY_RUN_SCHEDULER", "true")
    monkeypatch.setattr("stacksentry.api.MonitoringService.run_forever", fake_run_forever)
    app = create_app(Storage(tmp_path / "scheduler.db"), api_key="test-api-key")

    async with app.router.lifespan_context(app):
        await asyncio.wait_for(started.wait(), timeout=1)

    assert stopped.is_set()



def test_configuration_validation_rejects_example_api_key(tmp_path, monkeypatch):
    from stacksentry.config import validate_configuration

    monkeypatch.setenv("STACKSENTRY_API_KEY", "replace-this-with-a-long-random-secret")
    monkeypatch.setenv("STACKSENTRY_DB", str(tmp_path / "stacksentry.db"))
    monkeypatch.setenv("STACKSENTRY_MAX_CONCURRENT_CHECKS", "10")

    assert any(
        "private random value" in error for error in validate_configuration()
    )



def test_configuration_validation_accepts_valid_minimal_environment(tmp_path, monkeypatch):
    from stacksentry.config import validate_configuration

    monkeypatch.setenv("STACKSENTRY_API_KEY", "a" * 48)
    monkeypatch.setenv("STACKSENTRY_DB", str(tmp_path / "data" / "stacksentry.db"))
    monkeypatch.setenv("STACKSENTRY_MAX_CONCURRENT_CHECKS", "10")
    for name in (
        "STACKSENTRY_WEBHOOK_URLS",
        "STACKSENTRY_DISCORD_WEBHOOK_URLS",
        "STACKSENTRY_SMTP_HOST",
        "STACKSENTRY_EMAIL_FROM",
        "STACKSENTRY_EMAIL_TO",
    ):
        monkeypatch.delenv(name, raising=False)

    assert validate_configuration() == []


def test_configuration_validation_reports_invalid_settings(tmp_path, monkeypatch):
    from stacksentry.config import validate_configuration

    monkeypatch.setenv("STACKSENTRY_API_KEY", "short")
    monkeypatch.setenv("STACKSENTRY_DB", str(tmp_path / "stacksentry.db"))
    monkeypatch.setenv("STACKSENTRY_MAX_CONCURRENT_CHECKS", "0")
    monkeypatch.setenv("STACKSENTRY_WEBHOOK_URLS", "http://example.com/hook")
    monkeypatch.setenv("STACKSENTRY_SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("STACKSENTRY_EMAIL_FROM", "alerts@example.com")
    monkeypatch.delenv("STACKSENTRY_EMAIL_TO", raising=False)

    errors = validate_configuration()

    assert any("STACKSENTRY_API_KEY" in error for error in errors)
    assert any("MAX_CONCURRENT_CHECKS" in error for error in errors)
    assert any("HTTPS" in error for error in errors)
    assert any("SMTP notifications require" in error for error in errors)



def test_notification_delivery_history_requires_auth_and_respects_limit(tmp_path):
    store = Storage(tmp_path / "deliveries.db")
    client = TestClient(create_app(store, api_key="test-api-key"))
    headers = {"X-API-Key": "test-api-key"}
    store.record_notification_delivery(
        channel="webhook",
        event_type="incident.opened",
        monitor_id=7,
        status="delivered",
        attempts=1,
        error=None,
        delivered_at="2026-01-01T00:00:01+00:00",
        created_at="2026-01-01T00:00:00+00:00",
    )
    store.record_notification_delivery(
        channel="discord",
        event_type="incident.resolved",
        monitor_id=7,
        status="failed",
        attempts=3,
        error="HTTP 500",
        delivered_at=None,
        created_at="2026-01-01T00:01:00+00:00",
    )

    unauthorized = client.get("/api/v1/notifications/deliveries")
    assert unauthorized.status_code == 401

    response = client.get(
        "/api/v1/notifications/deliveries?limit=1",
        headers=headers,
    )
    assert response.status_code == 200
    deliveries = response.json()
    assert len(deliveries) == 1
    assert deliveries[0]["channel"] == "discord"
    assert deliveries[0]["event_type"] == "incident.resolved"
    assert deliveries[0]["status"] == "failed"
    assert deliveries[0]["attempts"] == 3


def test_notification_delivery_history_rejects_invalid_limits(tmp_path):
    client, _ = client_for(tmp_path)
    headers = {"X-API-Key": "test-api-key-that-is-long-enough"}

    assert client.get(
        "/api/v1/notifications/deliveries?limit=0",
        headers=headers,
    ).status_code == 422
    assert client.get(
        "/api/v1/notifications/deliveries?limit=501",
        headers=headers,
    ).status_code == 422

def test_dashboard_is_served_from_configured_directory(tmp_path, monkeypatch):
    from pathlib import Path

    dashboard_dir = tmp_path / "dashboard"
    dashboard_dir.mkdir()
    (dashboard_dir / "index.html").write_text(
        "<!doctype html><html><body>StackSentry dashboard</body></html>",
        encoding="utf-8",
    )
    monkeypatch.setenv("STACKSENTRY_DASHBOARD_DIR", str(dashboard_dir))

    app = create_app(Storage(tmp_path / "dashboard.db"), api_key="test-api-key")
    response = TestClient(app).get("/")

    assert response.status_code == 200
    assert "StackSentry dashboard" in response.text
