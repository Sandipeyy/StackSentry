"""Asynchronous HTTP monitor execution."""

from __future__ import annotations

import asyncio
import ipaddress
import socket
import ssl
import time
from datetime import UTC, datetime

import aiohttp

from stacksentry.models import CheckResult, Monitor
from stacksentry.security import UnsafeTargetError, validate_redirect, validate_target_url

MAX_RESPONSE_BYTES = 1_000_000
MAX_REDIRECTS = 5


def utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _failure_type(exc: Exception) -> str:
    if isinstance(exc, UnsafeTargetError):
        message = str(exc).lower()
        return "dns" if "resolve" in message else "security"
    if isinstance(exc, (asyncio.TimeoutError, TimeoutError)):
        return "timeout"
    if isinstance(exc, aiohttp.ClientError):
        message = str(exc).lower()
        return "dns" if "resolve" in message or "dns" in message else "http_client"
    if isinstance(exc, OSError):
        return "connection"
    return "check_error"


class PublicDNSResolver(aiohttp.abc.AbstractResolver):
    """Resolve a hostname and return only validated public addresses.

    aiohttp connects to these IP addresses directly while retaining the URL
    hostname for the HTTP Host header and TLS certificate verification.
    """

    async def resolve(self, host: str, port: int = 0, family: int = socket.AF_INET) -> list[dict[str, object]]:
        loop = asyncio.get_running_loop()
        try:
            records = await loop.getaddrinfo(
                host, port, family=family, type=socket.SOCK_STREAM,
                proto=socket.IPPROTO_TCP,
            )
        except OSError as exc:
            raise UnsafeTargetError(f"Could not resolve hostname: {exc}") from exc

        if not records:
            raise UnsafeTargetError("Hostname did not resolve to an IP address")

        resolved: list[dict[str, object]] = []
        for address_family, _, proto, _, sockaddr in records:
            address = sockaddr[0].split("%", maxsplit=1)[0]
            try:
                is_public = ipaddress.ip_address(address).is_global
            except ValueError as exc:
                raise UnsafeTargetError("Resolver returned an invalid IP address") from exc
            if not is_public:
                raise UnsafeTargetError(
                    "Hostname resolves to a private or special-use address"
                )
            resolved.append({
                "hostname": host,
                "host": address,
                "port": port,
                "family": address_family,
                "proto": proto or socket.IPPROTO_TCP,
                "flags": 0,
            })
        return resolved

    async def close(self) -> None:
        """Release resolver resources; no persistent resources are held."""


async def _perform_http_check(monitor: Monitor) -> CheckResult:
    """Run one HTTP check using connection-time validated DNS results."""
    started = time.perf_counter()
    status_code: int | None = None
    final_url = monitor.url
    error: str | None = None
    failure_type: str | None = None
    success = False

    try:
        current_url = await asyncio.to_thread(validate_target_url, monitor.url)
        timeout = aiohttp.ClientTimeout(total=monitor.timeout_seconds)
        connector = aiohttp.TCPConnector(
            resolver=PublicDNSResolver(),
            use_dns_cache=False,
            ssl=ssl.create_default_context(),
        )
        async with aiohttp.ClientSession(
            timeout=timeout,
            connector=connector,
            headers={"User-Agent": "StackSentry/0.9"},
            trust_env=False,
        ) as client:
            for redirect_count in range(MAX_REDIRECTS + 1):
                await asyncio.to_thread(validate_target_url, current_url)
                async with client.get(current_url, allow_redirects=False) as response:
                    status_code = response.status
                    if status_code in {301, 302, 303, 307, 308}:
                        location = response.headers.get("Location")
                        if not location:
                            raise RuntimeError(
                                "Redirect response did not include a Location header"
                            )
                        if redirect_count == MAX_REDIRECTS:
                            raise RuntimeError("Maximum redirect count exceeded")
                        current_url = await asyncio.to_thread(
                            validate_redirect, current_url, location
                        )
                        continue

                    body = bytearray()
                    async for chunk in response.content.iter_chunked(16_384):
                        remaining = MAX_RESPONSE_BYTES - len(body)
                        if remaining <= 0:
                            break
                        body.extend(chunk[:remaining])
                        if len(body) >= MAX_RESPONSE_BYTES:
                            break

                    final_url = str(response.url)
                    expected = status_code in monitor.expected_status_codes
                    keyword_found = monitor.keyword is None or monitor.keyword in body.decode(
                        response.charset or "utf-8", errors="replace"
                    )
                    success = expected and keyword_found
                    if not expected:
                        error = f"Unexpected HTTP status: {status_code}"
                        failure_type = "http_status"
                    elif not keyword_found:
                        error = f"Expected keyword not found: {monitor.keyword!r}"
                        failure_type = "keyword"
                    break

    except (
        aiohttp.ClientError,
        asyncio.TimeoutError,
        UnsafeTargetError,
        RuntimeError,
        OSError,
    ) as exc:
        error = f"{type(exc).__name__}: {exc}"
        failure_type = _failure_type(exc)
    except Exception as exc:  # Keep one broken target from stopping the scheduler.
        error = f"Unexpected error: {type(exc).__name__}: {exc}"
        failure_type = "check_error"

    elapsed = (time.perf_counter() - started) * 1000
    return CheckResult(
        monitor_id=monitor.id,
        checked_at=utc_now(),
        success=success,
        status_code=status_code,
        response_time_ms=round(elapsed, 2),
        error=error,
        final_url=final_url,
        failure_type=failure_type,
    )


def _public_addresses(host: str, port: int) -> list[tuple]:
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        literal = None
    if literal is not None:
        if not literal.is_global:
            raise UnsafeTargetError("Private or special-use addresses are not allowed")
        family = socket.AF_INET6 if literal.version == 6 else socket.AF_INET
        address = (str(literal), port, 0, 0) if family == socket.AF_INET6 else (str(literal), port)
        return [(family, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", address)]

    try:
        records = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise UnsafeTargetError(f"Could not resolve hostname: {exc}") from exc
    if not records:
        raise UnsafeTargetError("Hostname did not resolve to an address")
    for record in records:
        address = ipaddress.ip_address(record[4][0].split("%", maxsplit=1)[0])
        if not address.is_global:
            raise UnsafeTargetError("Hostname resolves to a private or special-use address")
    return records


def _connect_public(host: str, port: int, timeout: float) -> socket.socket:
    last_error: OSError | None = None
    for family, socktype, proto, _, address in _public_addresses(host, port):
        connection = socket.socket(family, socktype, proto)
        connection.settimeout(timeout)
        try:
            connection.connect(address)
            return connection
        except OSError as exc:
            last_error = exc
            connection.close()
    if last_error:
        raise last_error
    raise OSError("No usable public address was found")


def _advanced_check(monitor: Monitor) -> tuple[bool, str | None, str | None]:
    host = monitor.url
    config = monitor.target_config
    if not host or len(host) > 253 or host.lower() == "localhost":
        raise UnsafeTargetError("A valid public hostname is required")

    if monitor.monitor_type == "dns":
        records = _public_addresses(host, 443)
        addresses = sorted({record[4][0] for record in records})
        expected_ip = config.get("expected_ip")
        if expected_ip and expected_ip not in addresses:
            return False, f"Expected {expected_ip}; resolved {', '.join(addresses)}", "dns"
        return True, f"Resolved {', '.join(addresses)}", None

    port = int(config.get("port", 443 if monitor.monitor_type == "tls" else 0))
    if not 1 <= port <= 65535:
        raise ValueError("A valid TCP port is required")
    connection = _connect_public(host, port, monitor.timeout_seconds)
    if monitor.monitor_type == "tcp":
        connection.close()
        return True, f"TCP port {port} is reachable", None
    if monitor.monitor_type == "tls":
        context = ssl.create_default_context()
        try:
            with context.wrap_socket(connection, server_hostname=host) as secured:
                certificate = secured.getpeercert()
                expiry_value = certificate.get("notAfter")
                if not expiry_value:
                    raise ssl.SSLError("Certificate expiry could not be read")
                expiry = datetime.strptime(
                    expiry_value, "%b %d %H:%M:%S %Y %Z"
                ).replace(tzinfo=UTC)
                if expiry <= datetime.now(UTC):
                    return False, "TLS certificate has expired", "tls"
                return True, f"TLS certificate valid until {expiry.isoformat()}", None
        except Exception:
            connection.close()
            raise
    connection.close()
    raise ValueError(f"Unsupported monitor type: {monitor.monitor_type}")


async def perform_check(monitor: Monitor) -> CheckResult:
    """Run the configured monitor type without blocking the scheduler."""
    if monitor.monitor_type == "http":
        return await _perform_http_check(monitor)

    started = time.perf_counter()
    success = False
    error: str | None = None
    failure_type: str | None = None
    try:
        if monitor.monitor_type == "heartbeat":
            grace = int(
                monitor.target_config.get(
                    "heartbeat_timeout_seconds", monitor.interval_seconds * 2
                )
            )
            if not monitor.last_heartbeat_at:
                raise TimeoutError("No heartbeat has been received yet")
            last_seen = datetime.fromisoformat(
                monitor.last_heartbeat_at.replace("Z", "+00:00")
            ).astimezone(UTC)
            age = (datetime.now(UTC) - last_seen).total_seconds()
            if age > grace:
                raise TimeoutError(f"Heartbeat overdue by {int(age - grace)} seconds")
            success = True
        else:
            success, error, failure_type = await asyncio.wait_for(
                asyncio.to_thread(_advanced_check, monitor),
                timeout=monitor.timeout_seconds,
            )
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
        if isinstance(exc, (TimeoutError, socket.timeout, asyncio.TimeoutError)):
            failure_type = "timeout"
        elif isinstance(exc, UnsafeTargetError):
            failure_type = "dns"
        elif isinstance(exc, ssl.SSLError):
            failure_type = "tls"
        elif isinstance(exc, OSError):
            failure_type = "connection"
        else:
            failure_type = "check_error"

    return CheckResult(
        monitor_id=monitor.id,
        checked_at=utc_now(),
        success=success,
        status_code=None,
        response_time_ms=round((time.perf_counter() - started) * 1000, 2),
        error=error,
        final_url=monitor.url,
        failure_type=failure_type,
    )
