from stacksentry.models import CheckResult
from stacksentry.storage import Storage


def add_monitor(store: Storage, **settings):
    return store.add_monitor(
        name="docs",
        url="https://example.com",
        interval_seconds=60,
        timeout_seconds=5,
        expected_status_codes=(200,),
        keyword=None,
        created_at="2026-01-01T00:00:00+00:00",
        **settings,
    )


def result(monitor, minute, success, error=None):
    return CheckResult(
        monitor.id,
        f"2026-01-01T00:{minute:02d}:00+00:00",
        success,
        200 if success else 503,
        10.0,
        error,
        monitor.url,
        None if success else "http_status",
    )


def test_monitor_and_incident_lifecycle(tmp_path) -> None:
    store = Storage(tmp_path / "state.db")
    monitor = add_monitor(store)

    store.record_result(result(monitor, 1, False, "HTTP 503"))
    assert len(store.open_incidents()) == 1

    store.record_result(result(monitor, 2, True))
    assert store.open_incidents() == []
    assert len(store.recent_results(monitor.id)) == 2
    assert store.remove_monitor(monitor.id) is True
    assert store.get_monitor(monitor.id) is None


def test_incident_respects_failure_and_recovery_thresholds(tmp_path) -> None:
    store = Storage(tmp_path / "state.db")
    monitor = add_monitor(store, failure_threshold=2, recovery_threshold=2)

    store.record_result(result(monitor, 1, False, "first failure"))
    assert store.open_incidents() == []

    store.record_result(result(monitor, 2, False, "second failure"))
    incident = store.open_incidents()[0]
    assert incident["failure_count"] == 2
    assert incident["reason"] == "second failure"

    store.record_result(result(monitor, 3, True))
    assert store.open_incidents()[0]["recovery_count"] == 1

    store.record_result(result(monitor, 4, True))
    assert store.open_incidents() == []


def test_recovery_streak_resets_after_another_failure(tmp_path) -> None:
    store = Storage(tmp_path / "state.db")
    monitor = add_monitor(store, failure_threshold=1, recovery_threshold=2)

    store.record_result(result(monitor, 1, False, "outage"))
    store.record_result(result(monitor, 2, True))
    store.record_result(result(monitor, 3, False, "still down"))
    assert store.open_incidents()[0]["recovery_count"] == 0


def test_existing_database_gets_new_columns(tmp_path) -> None:
    database = tmp_path / "legacy.db"
    import sqlite3

    with sqlite3.connect(database) as connection:
        connection.executescript(
            """
            CREATE TABLE monitors (
                id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, url TEXT NOT NULL,
                interval_seconds INTEGER NOT NULL, timeout_seconds REAL NOT NULL,
                expected_status_codes TEXT NOT NULL, keyword TEXT, enabled INTEGER NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE check_results (
                id INTEGER PRIMARY KEY, monitor_id INTEGER NOT NULL, checked_at TEXT NOT NULL,
                success INTEGER NOT NULL, status_code INTEGER, response_time_ms REAL NOT NULL,
                error TEXT, final_url TEXT NOT NULL
            );
            CREATE TABLE incidents (
                id INTEGER PRIMARY KEY, monitor_id INTEGER NOT NULL, opened_at TEXT NOT NULL,
                resolved_at TEXT, reason TEXT NOT NULL
            );
            """
        )

    store = Storage(database)
    assert store.list_monitors() == []
