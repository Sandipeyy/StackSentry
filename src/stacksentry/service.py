"""Application service and bounded interval scheduler."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable

from stacksentry.config import max_concurrent_checks
from stacksentry.models import CheckResult, Monitor
from stacksentry.monitor import perform_check
from stacksentry.notifications import NotificationDispatcher
from stacksentry.storage import Storage

logger = logging.getLogger(__name__)
CheckFunction = Callable[[Monitor], Awaitable[CheckResult]]
RETRYABLE_STATUS_CODES = {408, 425, 429, 500, 502, 503, 504}
RETRYABLE_FAILURE_TYPES = {"timeout", "connection", "dns", "http_client", "tls"}


class MonitoringService:
    def __init__(
        self,
        storage: Storage,
        check_function: CheckFunction = perform_check,
        max_concurrency: int | None = None,
        notifier: NotificationDispatcher | None = None,
    ) -> None:
        self.storage = storage
        self.check_function = check_function
        self.notifier = notifier or NotificationDispatcher(storage)
        self.max_concurrency = (
            max_concurrent_checks() if max_concurrency is None else max_concurrency
        )
        if not 1 <= self.max_concurrency <= 100:
            raise ValueError("max_concurrency must be between 1 and 100")

    async def check(self, monitor_id: int) -> CheckResult:
        monitor = self.storage.get_monitor(monitor_id)
        if monitor is None:
            raise ValueError(f"Monitor {monitor_id} does not exist")

        result = await self._check_with_retries(monitor)
        events = self.storage.record_result(result)
        if events:
            await self.notifier.dispatch(events)
        return result

    async def _check_with_retries(self, monitor: Monitor) -> CheckResult:
        result: CheckResult | None = None
        for attempt in range(monitor.retries + 1):
            result = await self.check_function(monitor)
            if result.success or not self._should_retry(result):
                return result
            if attempt < monitor.retries:
                await asyncio.sleep(monitor.retry_delay_seconds)
        assert result is not None
        return result

    @staticmethod
    def _should_retry(result: CheckResult) -> bool:
        return (
            result.status_code in RETRYABLE_STATUS_CODES
            or result.failure_type in RETRYABLE_FAILURE_TYPES
        )

    async def _check_many(self, monitors: list[Monitor]) -> list[CheckResult]:
        semaphore = asyncio.Semaphore(self.max_concurrency)

        async def run_one(monitor: Monitor) -> CheckResult:
            async with semaphore:
                return await self.check(monitor.id)

        results = await asyncio.gather(
            *(run_one(monitor) for monitor in monitors),
            return_exceptions=True,
        )
        successful_results: list[CheckResult] = []
        for monitor, result in zip(monitors, results, strict=True):
            if isinstance(result, BaseException):
                logger.error(
                    "Monitor %s failed unexpectedly: %s",
                    monitor.name,
                    result,
                    exc_info=(type(result), result, result.__traceback__),
                )
                continue
            successful_results.append(result)
        return successful_results

    async def run_once(self) -> list[CheckResult]:
        """Check every enabled monitor without exceeding configured concurrency."""
        return await self._check_many(self.storage.list_monitors(enabled_only=True))

    async def run_forever(self, stop_event: asyncio.Event | None = None) -> None:
        """Run due monitors continuously while bounding concurrent network checks."""
        stop_event = stop_event or asyncio.Event()
        next_due: dict[int, float] = {}
        while not stop_event.is_set():
            now = time.monotonic()
            monitors = self.storage.list_monitors(enabled_only=True)
            active_ids = {monitor.id for monitor in monitors}
            next_due = {key: value for key, value in next_due.items() if key in active_ids}
            due = [monitor for monitor in monitors if now >= next_due.get(monitor.id, 0)]
            if due:
                await self._check_many(due)
                completed_at = time.monotonic()
                for monitor in due:
                    next_due[monitor.id] = completed_at + monitor.interval_seconds
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=0.5)
            except TimeoutError:
                pass
