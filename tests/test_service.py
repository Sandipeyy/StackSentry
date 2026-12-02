import asyncio

import pytest

from stacksentry.models import CheckResult
from stacksentry.service import MonitoringService
from stacksentry.storage import Storage


def add_monitor(store: Storage, name: str):
    return store.add_monitor(
        name=name,
        url="https://example.com",
        interval_seconds=60,
        timeout_seconds=5,
        expected_status_codes=(200,),
        keyword=None,
        created_at="2026-01-01T00:00:00+00:00",
    )


@pytest.mark.asyncio
async def test_run_once_respects_concurrency_limit(tmp_path) -> None:
    store = Storage(tmp_path / "state.db")
    monitors = [add_monitor(store, f"monitor-{index}") for index in range(5)]
    active = 0
    peak = 0

    async def fake_check(monitor):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.01)
        active -= 1
        return CheckResult(
            monitor_id=monitor.id,
            checked_at="2026-01-01T00:00:00+00:00",
            success=True,
            status_code=200,
            response_time_ms=1,
            error=None,
            final_url=monitor.url,
        )

    service = MonitoringService(store, check_function=fake_check, max_concurrency=2)
    results = await service.run_once()

    assert len(results) == len(monitors)
    assert peak == 2
    assert active == 0


@pytest.mark.asyncio
async def test_run_once_skips_paused_monitors(tmp_path) -> None:
    store = Storage(tmp_path / "state.db")
    active_monitor = add_monitor(store, "active")
    paused_monitor = add_monitor(store, "paused")
    store.set_monitor_enabled(paused_monitor.id, False)
    checked_ids = []

    async def fake_check(monitor):
        checked_ids.append(monitor.id)
        return CheckResult(
            monitor_id=monitor.id,
            checked_at="2026-01-01T00:00:00+00:00",
            success=True,
            status_code=200,
            response_time_ms=1,
            error=None,
            final_url=monitor.url,
        )

    service = MonitoringService(store, check_function=fake_check, max_concurrency=1)
    results = await service.run_once()

    assert checked_ids == [active_monitor.id]
    assert len(results) == 1
