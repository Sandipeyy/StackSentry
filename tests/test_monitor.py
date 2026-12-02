import httpx

from stacksentry.models import Monitor
from stacksentry.monitor import perform_check


def make_client_patch(monkeypatch, handler):
    original_client = httpx.AsyncClient

    def client_factory(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return original_client(*args, **kwargs)

    class HttpxShim:
        AsyncClient = staticmethod(client_factory)
        Timeout = httpx.Timeout

    monkeypatch.setattr("stacksentry.monitor.httpx", HttpxShim)
    monkeypatch.setattr("stacksentry.monitor.validate_target_url", lambda url: url)


async def test_successful_http_check(monkeypatch) -> None:
    def handler(request):
        return httpx.Response(200, text="service operational")

    make_client_patch(monkeypatch, handler)
    monitor = Monitor(
        1, "status", "https://status.example.test/", 60, 5, (200,), "operational", True
    )

    result = await perform_check(monitor)

    assert result.success is True
    assert result.status_code == 200
    assert result.error is None
    assert result.response_time_ms >= 0


async def test_unexpected_status_is_failure(monkeypatch) -> None:
    def handler(request):
        return httpx.Response(503)

    make_client_patch(monkeypatch, handler)
    monitor = Monitor(1, "status", "https://status.example.test/", 60, 5, (200,), None, True)

    result = await perform_check(monitor)

    assert result.success is False
    assert "Unexpected HTTP status" in (result.error or "")
