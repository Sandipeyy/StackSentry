import asyncio
import ipaddress
import socket

import aiohttp
import pytest
from aiohttp import web

from stacksentry.models import Monitor
from stacksentry.monitor import PublicDNSResolver, perform_check


class LoopbackResolver(aiohttp.abc.AbstractResolver):
    """Route test hostnames to a local test server without external DNS."""

    async def resolve(self, host, port=0, family=socket.AF_INET):
        return [{
            "hostname": host,
            "host": "127.0.0.1",
            "port": port,
            "family": socket.AF_INET,
            "proto": socket.IPPROTO_TCP,
            "flags": 0,
        }]

    async def close(self):
        pass


async def make_test_server(handler):
    app = web.Application()
    app.router.add_get("/", handler)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    return runner, port


def make_monitor(url, keyword=None):
    return Monitor(
        1, "status", url, 60, 5, (200,), keyword, True
    )


async def test_successful_http_check(monkeypatch):
    async def handler(request):
        return web.Response(status=200, text="service operational")

    runner, port = await make_test_server(handler)
    monkeypatch.setattr("stacksentry.monitor.PublicDNSResolver", LoopbackResolver)
    monkeypatch.setattr("stacksentry.monitor.validate_target_url", lambda url: url)
    try:
        result = await perform_check(
            make_monitor(f"http://status.example.test:{port}/", "operational")
        )
    finally:
        await runner.cleanup()

    assert result.success is True
    assert result.status_code == 200
    assert result.error is None
    assert result.response_time_ms >= 0


async def test_unexpected_status_is_failure(monkeypatch):
    async def handler(request):
        return web.Response(status=503)

    runner, port = await make_test_server(handler)
    monkeypatch.setattr("stacksentry.monitor.PublicDNSResolver", LoopbackResolver)
    monkeypatch.setattr("stacksentry.monitor.validate_target_url", lambda url: url)
    try:
        result = await perform_check(make_monitor(f"http://status.example.test:{port}/"))
    finally:
        await runner.cleanup()

    assert result.success is False
    assert result.status_code == 503
    assert "Unexpected HTTP status" in (result.error or "")


@pytest.mark.parametrize("address", ["127.0.0.1", "10.0.0.8", "169.254.169.254", "::1"])
async def test_connection_resolver_rejects_private_addresses(monkeypatch, address):
    loop = asyncio.get_running_loop()
    family = socket.AF_INET6 if ":" in address else socket.AF_INET

    async def resolve(*args, **kwargs):
        sockaddr = (address, 443, 0, 0) if family == socket.AF_INET6 else (address, 443)
        return [(family, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", sockaddr)]

    monkeypatch.setattr(loop, "getaddrinfo", resolve)
    resolver = PublicDNSResolver()

    with pytest.raises(ValueError, match="private or special-use"):
        await resolver.resolve("rebind.example.test", 443, family)


async def test_connection_resolver_returns_the_validated_public_ip(monkeypatch):
    loop = asyncio.get_running_loop()

    async def resolve(*args, **kwargs):
        return [(
            socket.AF_INET,
            socket.SOCK_STREAM,
            socket.IPPROTO_TCP,
            "",
            ("8.8.8.8", 443),
        )]

    monkeypatch.setattr(loop, "getaddrinfo", resolve)
    resolver = PublicDNSResolver()

    result = await resolver.resolve("status.example.test", 443, socket.AF_INET)

    assert len(result) == 1
    assert result[0]["hostname"] == "status.example.test"
    assert result[0]["host"] == "8.8.8.8"
    assert ipaddress.ip_address(result[0]["host"]).is_global


async def test_private_ip_redirect_is_rejected_before_following(monkeypatch):
    requests = 0

    async def handler(request):
        nonlocal requests
        requests += 1
        raise web.HTTPFound(location="http://127.0.0.1:8000/internal")

    runner, port = await make_test_server(handler)
    monkeypatch.setattr("stacksentry.monitor.PublicDNSResolver", LoopbackResolver)
    monkeypatch.setattr("stacksentry.monitor.validate_target_url", lambda url: url)
    try:
        result = await perform_check(make_monitor(f"http://status.example.test:{port}/"))
    finally:
        await runner.cleanup()

    assert result.success is False
    assert requests == 1
    assert "Private or special-use IP addresses" in (result.error or "")
