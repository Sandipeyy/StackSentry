"""Application service and lightweight interval scheduler."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable

from stacksentry.monitor import perform_check
from stacksentry.models import CheckResult, Monitor
from stacksentry.storage import Storage

logger = logging.getLogger(__name__)
CheckFunction = Callable[[Monitor], Awaitable[CheckResult]]


class MonitoringService:
    def __init__(self, storage: Storage, check_function: CheckFunction = perform_check) -> None:
        self.storage = storage
        self.check_function = check_function

    async def check(self, monitor_id: int) -> CheckResult:
        monitor = self.storage.get_monitor(monitor_id)
        if monitor is None:
            raise ValueError(f"Monitor {monitor_id} does not exist")
        result = await self.check_function(monitor)
        self.storage.record_result(result)
        return result

    async def run_once(self) -> list[CheckResult]:
        monitors = self.storage.list_monitors(enabled_only=True)
        return list(await asyncio.gather(*(self.check(monitor.id) for monitor in monitors)))

    async def run_forever(self, stop_event: asyncio.Event | None = None) -> None:
        """Run due monitors continuously; each monitor keeps its own interval."""
        stop_event = stop_event or asyncio.Event()
        next_due: dict[int, float] = {}
        while not stop_event.is_set():
            now = time.monotonic()
            monitors = self.storage.list_monitors(enabled_only=True)
            active_ids = {monitor.id for monitor in monitors}
            next_due = {key: value for key, value in next_due.items() if key in active_ids}
            due = [monitor for monitor in monitors if now >= next_due.get(monitor.id, 0)]
            if due:
                tasks = [self.check(monitor.id) for monitor in due]
                results = await asyncio.gather(*tasks, return_exceptions=True)
                for monitor, result in zip(due, results, strict=True):
                    if isinstance(result, Exception):
                        logger.error(
                            "Monitor %s failed unexpectedly: %s",
                            monitor.name,
                            result,
                            exc_info=(type(result), result, result.__traceback__),
                        )
                    next_due[monitor.id] = time.monotonic() + monitor.interval_seconds
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=0.5)
            except TimeoutError:
                pass
