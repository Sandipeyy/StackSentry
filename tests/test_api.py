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
