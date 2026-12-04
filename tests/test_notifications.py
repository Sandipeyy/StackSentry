import httpx
import pytest

from stacksentry.models import CheckResult
from stacksentry.notifications import NotificationDispatcher, configured_targets
from stacksentry.storage import Storage


def add_monitor(store: Storage, **settings):
    return store.add_monitor(
        name="homepage",
        url="https://example.com",
        interval_seconds=60,
        timeout_seconds=5,
        expected_status_codes=(200,),
        keyword=None,
        created_at="2026-01-01T00:00:00+00:00",
        **settings,
    )


def result(monitor, *, success: bool, checked_at: str, error: str | None = None):
    return CheckResult(
        monitor_id=monitor.id,
        checked_at=checked_at,
        success=success,
        status_code=200 if success else 503,
        response_time_ms=10,
        error=error,
        final_url=monitor.url,
    )


def test_incident_transitions_emit_one_event_each(tmp_path):
    store = Storage(tmp_path / "notifications.db")
    monitor = add_monitor(store, failure_threshold=2, recovery_threshold=2)

    assert store.record_result(result(
        monitor, success=False, checked_at="2026-01-01T00:00:00+00:00", error="HTTP 503"
    )) == []
    opened = store.record_result(result(
        monitor, success=False, checked_at="2026-01-01T00:01:00+00:00", error="HTTP 503"
    ))
    assert len(opened) == 1
    assert opened[0]["event_type"] == "incident.opened"

    assert store.record_result(result(
        monitor, success=True, checked_at="2026-01-01T00:02:00+00:00"
    )) == []
    resolved = store.record_result(result(
        monitor, success=True, checked_at="2026-01-01T00:03:00+00:00"
    ))
    assert len(resolved) == 1
    assert resolved[0]["event_type"] == "incident.resolved"


def test_configured_targets_are_loaded_from_environment(monkeypatch):
    monkeypatch.setenv(
        "STACKSENTRY_WEBHOOK_URLS",
        "https://hooks.example/one, https://hooks.example/two",
    )
    monkeypatch.setenv(
        "STACKSENTRY_DISCORD_WEBHOOK_URLS",
        "https://discord.com/api/webhooks/123/token",
    )
    targets = configured_targets()
    assert [target.channel for target in targets] == ["webhook", "webhook", "discord"]


@pytest.mark.asyncio
async def test_webhook_delivery_is_recorded(tmp_path, monkeypatch):
    store = Storage(tmp_path / "notifications.db")
    monitor = add_monitor(store)
    monkeypatch.setenv("STACKSENTRY_WEBHOOK_URLS", "https://hooks.example/incident")
    monkeypatch.delenv("STACKSENTRY_DISCORD_WEBHOOK_URLS", raising=False)

    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(204)

    dispatcher = NotificationDispatcher(
        store,
        http_transport=httpx.MockTransport(handler),
    )
    await dispatcher.dispatch([{
        "event_type": "incident.opened",
        "incident_id": 12,
        "monitor_id": monitor.id,
        "monitor_name": monitor.name,
        "url": monitor.url,
        "occurred_at": "2026-01-01T00:00:00+00:00",
        "reason": "HTTP 503",
        "failure_count": 3,
    }])

    assert len(requests) == 1
    assert requests[0].url.scheme == "https"
    assert requests[0].read()
    deliveries = store.recent_notification_deliveries()
    assert len(deliveries) == 1
    assert deliveries[0]["status"] == "delivered"
    assert deliveries[0]["attempts"] == 1


@pytest.mark.asyncio
async def test_failed_webhook_retries_and_is_recorded(tmp_path, monkeypatch):
    store = Storage(tmp_path / "notifications.db")
    monkeypatch.setenv("STACKSENTRY_WEBHOOK_URLS", "https://hooks.example/incident")
    monkeypatch.delenv("STACKSENTRY_DISCORD_WEBHOOK_URLS", raising=False)
    calls = 0

    def handler(request):
        nonlocal calls
        calls += 1
        return httpx.Response(500)

    dispatcher = NotificationDispatcher(
        store,
        http_transport=httpx.MockTransport(handler),
    )
    await dispatcher.dispatch([{
        "event_type": "incident.resolved",
        "incident_id": 13,
        "monitor_id": 1,
        "monitor_name": "homepage",
        "url": "https://example.com",
        "occurred_at": "2026-01-01T00:00:00+00:00",
        "reason": "HTTP 503",
        "failure_count": 3,
    }])

    assert calls == 3
    delivery = store.recent_notification_deliveries()[0]
    assert delivery["status"] == "failed"
    assert delivery["attempts"] == 3
    assert "500" in delivery["error"]


@pytest.mark.asyncio
async def test_non_https_webhook_is_rejected_and_logged(tmp_path, monkeypatch):
    store = Storage(tmp_path / "notifications.db")
    monkeypatch.setenv("STACKSENTRY_WEBHOOK_URLS", "http://hooks.example/incident")
    monkeypatch.delenv("STACKSENTRY_DISCORD_WEBHOOK_URLS", raising=False)
    dispatcher = NotificationDispatcher(store)
    await dispatcher.dispatch([{
        "event_type": "incident.opened",
        "incident_id": 14,
        "monitor_id": 1,
        "monitor_name": "homepage",
        "url": "https://example.com",
        "occurred_at": "2026-01-01T00:00:00+00:00",
        "reason": "timeout",
        "failure_count": 1,
    }])
    delivery = store.recent_notification_deliveries()[0]
    assert delivery["status"] == "failed"
    assert delivery["attempts"] == 1
    assert "HTTPS" in delivery["error"]


@pytest.mark.asyncio
async def test_discord_delivery_uses_message_content_payload(tmp_path, monkeypatch):
    store = Storage(tmp_path / "discord-notifications.db")
    monkeypatch.delenv("STACKSENTRY_WEBHOOK_URLS", raising=False)
    monkeypatch.setenv(
        "STACKSENTRY_DISCORD_WEBHOOK_URLS",
        "https://discord.com/api/webhooks/123/secret-token",
    )
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(204)

    dispatcher = NotificationDispatcher(
        store,
        http_transport=httpx.MockTransport(handler),
    )
    await dispatcher.dispatch([{
        "event_type": "incident.opened",
        "incident_id": 21,
        "monitor_id": 1,
        "monitor_name": "homepage",
        "url": "https://example.com",
        "occurred_at": "2026-01-01T00:00:00+00:00",
        "reason": "HTTP 503",
        "failure_count": 3,
    }])

    assert len(requests) == 1
    assert requests[0].url.host == "discord.com"
    payload = requests[0].read().decode()
    assert '"content"' in payload
    assert '"embeds"' in payload
    assert "Incident opened" in payload
    assert "homepage" in payload
    assert "HTTP 503" in payload
    assert "google.com/s2/favicons" in payload
    assert '"allowed_mentions"' in payload
    delivery = store.recent_notification_deliveries()[0]
    assert delivery["channel"] == "discord"
    assert delivery["status"] == "delivered"


@pytest.mark.asyncio
async def test_webhook_retry_can_recover_on_second_attempt(tmp_path, monkeypatch):
    store = Storage(tmp_path / "retry-notifications.db")
    monkeypatch.setenv("STACKSENTRY_WEBHOOK_URLS", "https://hooks.example/incident")
    monkeypatch.delenv("STACKSENTRY_DISCORD_WEBHOOK_URLS", raising=False)
    responses = iter([503, 204])
    calls = 0

    def handler(request):
        nonlocal calls
        calls += 1
        return httpx.Response(next(responses))

    dispatcher = NotificationDispatcher(
        store,
        http_transport=httpx.MockTransport(handler),
    )
    await dispatcher.dispatch([{
        "event_type": "incident.resolved",
        "incident_id": 22,
        "monitor_id": 1,
        "monitor_name": "homepage",
        "url": "https://example.com",
        "occurred_at": "2026-01-01T00:00:00+00:00",
        "reason": "Recovered",
        "failure_count": 3,
    }])

    assert calls == 2
    delivery = store.recent_notification_deliveries()[0]
    assert delivery["status"] == "delivered"
    assert delivery["attempts"] == 2
    assert delivery["error"] is None


def test_email_delivery_builds_message_and_uses_starttls(monkeypatch):
    import smtplib

    from stacksentry.notifications import NotificationDispatcher

    sent = []

    class FakeSMTP:
        def __init__(self, host, port, timeout):
            assert host == "smtp.example.test"
            assert port == 587
            assert timeout == 10

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def starttls(self, context):
            assert context is not None

        def login(self, username, password):
            assert username == "alerts@example.test"
            assert password == "test-app-password"

        def send_message(self, message):
            sent.append(message)

    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    monkeypatch.setenv("STACKSENTRY_SMTP_HOST", "smtp.example.test")
    monkeypatch.setenv("STACKSENTRY_SMTP_PORT", "587")
    monkeypatch.setenv("STACKSENTRY_SMTP_USERNAME", "alerts@example.test")
    monkeypatch.setenv("STACKSENTRY_SMTP_PASSWORD", "test-app-password")
    monkeypatch.setenv("STACKSENTRY_SMTP_STARTTLS", "true")
    monkeypatch.setenv("STACKSENTRY_SMTP_SSL", "false")
    monkeypatch.setenv("STACKSENTRY_EMAIL_FROM", "alerts@example.test")
    monkeypatch.setenv(
        "STACKSENTRY_EMAIL_TO",
        "first@example.test, second@example.test",
    )

    NotificationDispatcher._send_email({
        "event_type": "incident.opened",
        "incident_id": 23,
        "monitor_id": 1,
        "monitor_name": "homepage",
        "url": "https://example.com",
        "occurred_at": "2026-01-01T00:00:00+00:00",
        "reason": "HTTP 503",
        "failure_count": 2,
    })

    assert len(sent) == 1
    assert sent[0]["From"] == "alerts@example.test"
    assert sent[0]["To"] == "first@example.test, second@example.test"
    assert "incident opened" in sent[0]["Subject"]
    assert "homepage" in sent[0].get_content()
    assert "HTTP 503" in sent[0].get_content()


def test_email_delivery_supports_implicit_tls(monkeypatch):
    import smtplib

    sent = []

    class FakeSMTPSSL:
        def __init__(self, host, port, context, timeout):
            assert host == "smtp.example.test"
            assert port == 465
            assert context is not None
            assert timeout == 10

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def send_message(self, message):
            sent.append(message)

    monkeypatch.setattr(smtplib, "SMTP_SSL", FakeSMTPSSL)
    monkeypatch.setenv("STACKSENTRY_SMTP_HOST", "smtp.example.test")
    monkeypatch.setenv("STACKSENTRY_SMTP_PORT", "465")
    monkeypatch.setenv("STACKSENTRY_SMTP_SSL", "true")
    monkeypatch.setenv("STACKSENTRY_SMTP_STARTTLS", "false")
    monkeypatch.setenv("STACKSENTRY_EMAIL_FROM", "alerts@example.test")
    monkeypatch.setenv("STACKSENTRY_EMAIL_TO", "owner@example.test")
    monkeypatch.delenv("STACKSENTRY_SMTP_USERNAME", raising=False)
    monkeypatch.delenv("STACKSENTRY_SMTP_PASSWORD", raising=False)

    NotificationDispatcher._send_email({
        "event_type": "incident.resolved",
        "incident_id": 24,
        "monitor_id": 1,
        "monitor_name": "homepage",
        "url": "https://example.com",
        "occurred_at": "2026-01-01T00:00:00+00:00",
        "reason": "Recovered",
        "failure_count": 2,
    })

    assert len(sent) == 1
    assert "Incident resolved" in sent[0].get_content()
