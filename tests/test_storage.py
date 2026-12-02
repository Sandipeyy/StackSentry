from stacksentry.models import CheckResult
from stacksentry.storage import Storage


def test_monitor_and_incident_lifecycle(tmp_path) -> None:
    store = Storage(tmp_path / "state.db")
    monitor = store.add_monitor(
        name="docs",
        url="https://example.com",
        interval_seconds=60,
        timeout_seconds=5,
        expected_status_codes=(200,),
        keyword=None,
        created_at="2026-01-01T00:00:00+00:00",
    )

    failed = CheckResult(monitor.id, "2026-01-01T00:01:00+00:00", False, 503, 12.5, "HTTP 503", monitor.url)
    store.record_result(failed)
    assert len(store.open_incidents()) == 1

    recovered = CheckResult(monitor.id, "2026-01-01T00:02:00+00:00", True, 200, 10.0, None, monitor.url)
    store.record_result(recovered)
    assert store.open_incidents() == []
    assert len(store.recent_results(monitor.id)) == 2
    assert store.remove_monitor(monitor.id) is True
    assert store.get_monitor(monitor.id) is None
