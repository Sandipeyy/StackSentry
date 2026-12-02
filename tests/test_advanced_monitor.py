from datetime import UTC, datetime

from stacksentry.models import Monitor
from stacksentry.monitor import perform_check


def make_monitor(monitor_type, url, target_config=None, last_heartbeat_at=None):
    return Monitor(
        id=1,
        name="test-monitor",
        url=url,
        interval_seconds=60,
        timeout_seconds=2,
        expected_status_codes=(200,),
        keyword=None,
        enabled=True,
        monitor_type=monitor_type,
        target_config=target_config or {},
        last_heartbeat_at=last_heartbeat_at,
    )


async def test_dns_check_accepts_public_resolution(monkeypatch):
    record = (2, 1, 6, "", ("93.184.216.34", 443))
    monkeypatch.setattr("stacksentry.monitor.socket.getaddrinfo", lambda *args, **kwargs: [record])
    result = await perform_check(make_monitor("dns", "example.com"))
    assert result.success is True
    assert result.failure_type is None


async def test_dns_check_detects_expected_ip_mismatch(monkeypatch):
    record = (2, 1, 6, "", ("93.184.216.34", 443))
    monkeypatch.setattr("stacksentry.monitor.socket.getaddrinfo", lambda *args, **kwargs: [record])
    monitor = make_monitor("dns", "example.com", {"expected_ip": "93.184.216.35"})
    result = await perform_check(monitor)
    assert result.success is False
    assert "Expected" in (result.error or "")


async def test_tcp_check_reports_reachable_port(monkeypatch):
    class FakeSocket:
        def close(self):
            pass

    monkeypatch.setattr("stacksentry.monitor._connect_public", lambda *args: FakeSocket())
    result = await perform_check(make_monitor("tcp", "example.com", {"port": 443}))
    assert result.success is True
    assert "443" in (result.error or "")


async def test_heartbeat_requires_recent_ping():
    missing = await perform_check(
        make_monitor(
            "heartbeat",
            "heartbeat://worker",
            {"heartbeat_timeout_seconds": 120},
        )
    )
    assert missing.success is False
    assert missing.failure_type == "timeout"

    now = datetime.now(UTC).isoformat(timespec="seconds")
    current = await perform_check(
        make_monitor("heartbeat", "heartbeat://worker", {"heartbeat_timeout_seconds": 120}, now)
    )
    assert current.success is True
