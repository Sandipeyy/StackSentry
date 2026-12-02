"""Asynchronous HTTP monitor execution."""

from __future__ import annotations

import time
from datetime import UTC, datetime

import httpx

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
    if isinstance(exc, httpx.TimeoutException):
        return "timeout"
    if isinstance(exc, httpx.ConnectError):
        message = str(exc).lower()
        return "dns" if "resolve" in message or "dns" in message else "connection"
    if isinstance(exc, httpx.HTTPError):
        return "http_client"
    if isinstance(exc, OSError):
        return "connection"
    return "check_error"


async def perform_check(monitor: Monitor) -> CheckResult:
    """Run one HTTP check, recording timing and a concise failure reason."""
    started = time.perf_counter()
    status_code: int | None = None
    final_url = monitor.url
    error: str | None = None
    failure_type: str | None = None
    success = False

    try:
        current_url = validate_target_url(monitor.url)
        timeout = httpx.Timeout(monitor.timeout_seconds)
        async with httpx.AsyncClient(
            timeout=timeout,
            follow_redirects=False,
            headers={"User-Agent": "StackSentry/0.3"},
        ) as client:
            for redirect_count in range(MAX_REDIRECTS + 1):
                validate_target_url(current_url)
                async with client.stream("GET", current_url) as response:
                    status_code = response.status_code
                    if status_code in {301, 302, 303, 307, 308}:
                        location = response.headers.get("location")
                        if not location:
                            raise RuntimeError(
                                "Redirect response did not include a Location header"
                            )
                        if redirect_count == MAX_REDIRECTS:
                            raise RuntimeError("Maximum redirect count exceeded")
                        current_url = validate_redirect(current_url, location)
                        continue

                    body = bytearray()
                    async for chunk in response.aiter_bytes():
                        remaining = MAX_RESPONSE_BYTES - len(body)
                        if remaining <= 0:
                            break
                        body.extend(chunk[:remaining])
                        if len(body) >= MAX_RESPONSE_BYTES:
                            break
                    final_url = str(response.url)
                    expected = status_code in monitor.expected_status_codes
                    keyword_found = monitor.keyword is None or monitor.keyword in body.decode(
                        response.encoding or "utf-8", errors="replace"
                    )
                    success = expected and keyword_found
                    if not expected:
                        error = f"Unexpected HTTP status: {status_code}"
                        failure_type = "http_status"
                    elif not keyword_found:
                        error = f"Expected keyword not found: {monitor.keyword!r}"
                        failure_type = "keyword"
                    break

    except (httpx.HTTPError, UnsafeTargetError, RuntimeError, OSError) as exc:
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
