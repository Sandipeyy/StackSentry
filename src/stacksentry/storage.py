"""SQLite persistence for monitors, check history, and incident state."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from stacksentry.models import CheckResult, Monitor, MonitorSummary


class Storage:
    def __init__(self, database_path: Path | str) -> None:
        self.database_path = Path(database_path).expanduser()
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self.initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    def initialize(self) -> None:
        with self._connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS monitors (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL UNIQUE,
                    url TEXT NOT NULL,
                    interval_seconds INTEGER NOT NULL CHECK(interval_seconds >= 10),
                    timeout_seconds REAL NOT NULL CHECK(timeout_seconds > 0),
                    expected_status_codes TEXT NOT NULL,
                    keyword TEXT,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL,
                    failure_threshold INTEGER NOT NULL DEFAULT 1,
                    recovery_threshold INTEGER NOT NULL DEFAULT 1,
                    retries INTEGER NOT NULL DEFAULT 0,
                    retry_delay_seconds REAL NOT NULL DEFAULT 1.0,
                    monitor_type TEXT NOT NULL DEFAULT 'http',
                    target_config TEXT NOT NULL DEFAULT '{}',
                    last_heartbeat_at TEXT
                );
                CREATE TABLE IF NOT EXISTS check_results (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    monitor_id INTEGER NOT NULL REFERENCES monitors(id) ON DELETE CASCADE,
                    checked_at TEXT NOT NULL,
                    success INTEGER NOT NULL,
                    status_code INTEGER,
                    response_time_ms REAL NOT NULL,
                    error TEXT,
                    final_url TEXT NOT NULL,
                    failure_type TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_results_monitor_checked
                    ON check_results(monitor_id, checked_at DESC);
                CREATE TABLE IF NOT EXISTS incidents (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    monitor_id INTEGER NOT NULL REFERENCES monitors(id) ON DELETE CASCADE,
                    opened_at TEXT NOT NULL,
                    resolved_at TEXT,
                    reason TEXT NOT NULL,
                    failure_count INTEGER NOT NULL DEFAULT 0,
                    recovery_count INTEGER NOT NULL DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS idx_incidents_open
                    ON incidents(monitor_id, resolved_at);
                CREATE TABLE IF NOT EXISTS status_pages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    slug TEXT NOT NULL UNIQUE,
                    description TEXT NOT NULL DEFAULT '',
                    is_public INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS status_page_monitors (
                    status_page_id INTEGER NOT NULL REFERENCES status_pages(id) ON DELETE CASCADE,
                    monitor_id INTEGER NOT NULL REFERENCES monitors(id) ON DELETE CASCADE,
                    PRIMARY KEY (status_page_id, monitor_id)
                );
                CREATE TABLE IF NOT EXISTS notification_deliveries (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    channel TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    monitor_id INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    attempts INTEGER NOT NULL,
                    error TEXT,
                    delivered_at TEXT,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_notification_deliveries_created
                    ON notification_deliveries(created_at DESC);
                """
            )
            self._ensure_columns(
                connection,
                "monitors",
                {
                    "failure_threshold": "INTEGER NOT NULL DEFAULT 1",
                    "recovery_threshold": "INTEGER NOT NULL DEFAULT 1",
                    "retries": "INTEGER NOT NULL DEFAULT 0",
                    "retry_delay_seconds": "REAL NOT NULL DEFAULT 1.0",
                    "monitor_type": "TEXT NOT NULL DEFAULT 'http'",
                    "target_config": "TEXT NOT NULL DEFAULT '{}'",
                    "last_heartbeat_at": "TEXT",
                },
            )
            self._ensure_columns(
                connection,
                "check_results",
                {"failure_type": "TEXT"},
            )
            self._ensure_columns(
                connection,
                "incidents",
                {
                    "failure_count": "INTEGER NOT NULL DEFAULT 0",
                    "recovery_count": "INTEGER NOT NULL DEFAULT 0",
                },
            )

    @staticmethod
    def _ensure_columns(
        connection: sqlite3.Connection, table: str, columns: dict[str, str]
    ) -> None:
        existing = {
            row["name"] for row in connection.execute(f"PRAGMA table_info({table})")
        }
        for name, definition in columns.items():
            if name not in existing:
                connection.execute(
                    f"ALTER TABLE {table} ADD COLUMN {name} {definition}"
                )

    @staticmethod
    def _monitor(row: sqlite3.Row) -> Monitor:
        return Monitor(
            id=row["id"],
            name=row["name"],
            url=row["url"],
            interval_seconds=row["interval_seconds"],
            timeout_seconds=row["timeout_seconds"],
            expected_status_codes=tuple(json.loads(row["expected_status_codes"])),
            keyword=row["keyword"],
            enabled=bool(row["enabled"]),
            failure_threshold=row["failure_threshold"],
            recovery_threshold=row["recovery_threshold"],
            retries=row["retries"],
            retry_delay_seconds=row["retry_delay_seconds"],
            monitor_type=row["monitor_type"],
            target_config=json.loads(row["target_config"]),
            last_heartbeat_at=row["last_heartbeat_at"],
        )

    @staticmethod
    def _result(row: sqlite3.Row) -> CheckResult:
        return CheckResult(
            monitor_id=row["monitor_id"],
            checked_at=row["checked_at"],
            success=bool(row["success"]),
            status_code=row["status_code"],
            response_time_ms=row["response_time_ms"],
            error=row["error"],
            final_url=row["final_url"],
            failure_type=row["failure_type"],
        )

    def add_monitor(
        self,
        *,
        name: str,
        url: str,
        interval_seconds: int,
        timeout_seconds: float,
        expected_status_codes: tuple[int, ...],
        keyword: str | None,
        created_at: str,
        failure_threshold: int = 1,
        recovery_threshold: int = 1,
        retries: int = 0,
        retry_delay_seconds: float = 1.0,
        monitor_type: str = "http",
        target_config: dict[str, Any] | None = None,
    ) -> Monitor:
        with self._connect() as connection:
            cursor = connection.execute(
                """INSERT INTO monitors
                (name, url, interval_seconds, timeout_seconds, expected_status_codes,
                 keyword, created_at, failure_threshold, recovery_threshold, retries,
                 retry_delay_seconds, monitor_type, target_config)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    name, url, interval_seconds, timeout_seconds,
                    json.dumps(expected_status_codes), keyword, created_at,
                    failure_threshold, recovery_threshold, retries, retry_delay_seconds,
                    monitor_type, json.dumps(target_config or {}),
                ),
            )
            row = connection.execute(
                "SELECT * FROM monitors WHERE id = ?", (cursor.lastrowid,)
            ).fetchone()
        return self._monitor(row)

    def get_monitor(self, monitor_id: int) -> Monitor | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM monitors WHERE id = ?", (monitor_id,)
            ).fetchone()
        return self._monitor(row) if row else None

    def list_monitors(self, enabled_only: bool = False) -> list[Monitor]:
        query = "SELECT * FROM monitors"
        if enabled_only:
            query += " WHERE enabled = 1"
        query += " ORDER BY id"
        with self._connect() as connection:
            rows = connection.execute(query).fetchall()
        return [self._monitor(row) for row in rows]

    def record_heartbeat(self, monitor_id: int, received_at: str) -> bool:
        """Record a heartbeat received from an external scheduled job."""
        with self._connect() as connection:
            cursor = connection.execute(
                "UPDATE monitors SET last_heartbeat_at = ? "
                "WHERE id = ? AND monitor_type = 'heartbeat'",
                (received_at, monitor_id),
            )
        return cursor.rowcount > 0

    def set_monitor_enabled(self, monitor_id: int, enabled: bool) -> bool:
        """Enable or pause a monitor without deleting its history."""
        with self._connect() as connection:
            cursor = connection.execute(
                "UPDATE monitors SET enabled = ? WHERE id = ?",
                (int(enabled), monitor_id),
            )
        return cursor.rowcount > 0

    def remove_monitor(self, monitor_id: int) -> bool:
        with self._connect() as connection:
            cursor = connection.execute("DELETE FROM monitors WHERE id = ?", (monitor_id,))
        return cursor.rowcount > 0

    def record_result(self, result: CheckResult) -> list[dict[str, Any]]:
        """Persist a check and return incident transitions created by this result."""
        events: list[dict[str, Any]] = []
        with self._connect() as connection:
            connection.execute(
                """INSERT INTO check_results
                (monitor_id, checked_at, success, status_code, response_time_ms,
                 error, final_url, failure_type)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    result.monitor_id, result.checked_at, int(result.success),
                    result.status_code, result.response_time_ms, result.error,
                    result.final_url, result.failure_type,
                ),
            )
            monitor = connection.execute(
                "SELECT name, url, failure_threshold, recovery_threshold "
                "FROM monitors WHERE id = ?",
                (result.monitor_id,),
            ).fetchone()
            if monitor is None:
                return events

            incident = connection.execute(
                "SELECT * FROM incidents WHERE monitor_id = ? AND resolved_at IS NULL "
                "ORDER BY id DESC LIMIT 1",
                (result.monitor_id,),
            ).fetchone()

            if incident is None:
                if result.success:
                    return events
                failures = self._consecutive_count(connection, result.monitor_id, False)
                if failures >= monitor["failure_threshold"]:
                    cursor = connection.execute(
                        """INSERT INTO incidents
                        (monitor_id, opened_at, reason, failure_count)
                        VALUES (?, ?, ?, ?)""",
                        (
                            result.monitor_id, result.checked_at,
                            result.error or "Check failed", failures,
                        ),
                    )
                    events.append({
                        "event_type": "incident.opened",
                        "incident_id": cursor.lastrowid,
                        "monitor_id": result.monitor_id,
                        "monitor_name": monitor["name"],
                        "url": monitor["url"],
                        "occurred_at": result.checked_at,
                        "reason": result.error or "Check failed",
                        "failure_count": failures,
                    })
                return events

            if result.success:
                recoveries = incident["recovery_count"] + 1
                connection.execute(
                    "UPDATE incidents SET recovery_count = ? WHERE id = ?",
                    (recoveries, incident["id"]),
                )
                if recoveries >= monitor["recovery_threshold"]:
                    connection.execute(
                        "UPDATE incidents SET resolved_at = ? WHERE id = ?",
                        (result.checked_at, incident["id"]),
                    )
                    events.append({
                        "event_type": "incident.resolved",
                        "incident_id": incident["id"],
                        "monitor_id": result.monitor_id,
                        "monitor_name": monitor["name"],
                        "url": monitor["url"],
                        "occurred_at": result.checked_at,
                        "reason": incident["reason"],
                        "failure_count": incident["failure_count"],
                    })
            else:
                connection.execute(
                    """UPDATE incidents
                    SET failure_count = failure_count + 1, recovery_count = 0
                    WHERE id = ?""",
                    (incident["id"],),
                )
        return events


    def create_status_page(
        self, *, title: str, slug: str, description: str,
        monitor_ids: list[int], created_at: str,
    ) -> dict[str, Any]:
        with self._connect() as connection:
            cursor = connection.execute(
                """INSERT INTO status_pages
                (title, slug, description, is_public, created_at)
                VALUES (?, ?, ?, 1, ?)""",
                (title, slug, description, created_at),
            )
            page_id = cursor.lastrowid
            connection.executemany(
                "INSERT INTO status_page_monitors (status_page_id, monitor_id) VALUES (?, ?)",
                [(page_id, monitor_id) for monitor_id in monitor_ids],
            )
            row = connection.execute(
                "SELECT * FROM status_pages WHERE id = ?", (page_id,)
            ).fetchone()
        return dict(row)

    def list_status_pages(self) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT p.*, COUNT(pm.monitor_id) AS monitor_count FROM status_pages p "
                "LEFT JOIN status_page_monitors pm ON pm.status_page_id = p.id "
                "GROUP BY p.id ORDER BY p.id DESC"
            ).fetchall()
        return [dict(row) for row in rows]

    def get_status_page(self, slug: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            page = connection.execute(
                "SELECT * FROM status_pages WHERE slug = ? AND is_public = 1", (slug,)
            ).fetchone()
            if page is None:
                return None
            rows = connection.execute(
                """SELECT m.id, m.name, m.monitor_type, m.enabled,
                          r.checked_at, r.success, r.response_time_ms,
                          i.opened_at, i.reason
                   FROM status_page_monitors pm
                   JOIN monitors m ON m.id = pm.monitor_id
                   LEFT JOIN check_results r ON r.id = (
                       SELECT MAX(r2.id) FROM check_results r2 WHERE r2.monitor_id = m.id
                   )
                   LEFT JOIN incidents i ON i.id = (
                       SELECT MAX(i2.id) FROM incidents i2
                       WHERE i2.monitor_id = m.id AND i2.resolved_at IS NULL
                   )
                   WHERE pm.status_page_id = ? ORDER BY m.id""",
                (page["id"],),
            ).fetchall()
        return {"page": dict(page), "monitors": [dict(row) for row in rows]}

    def delete_status_page(self, page_id: int) -> bool:
        with self._connect() as connection:
            cursor = connection.execute("DELETE FROM status_pages WHERE id = ?", (page_id,))
        return cursor.rowcount > 0

    def record_notification_delivery(
        self,
        *,
        channel: str,
        event_type: str,
        monitor_id: int,
        status: str,
        attempts: int,
        error: str | None,
        delivered_at: str | None,
        created_at: str,
    ) -> None:
        with self._connect() as connection:
            connection.execute(
                """INSERT INTO notification_deliveries
                (channel, event_type, monitor_id, status, attempts, error,
                 delivered_at, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    channel, event_type, monitor_id, status, attempts, error,
                    delivered_at, created_at,
                ),
            )

    def recent_notification_deliveries(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM notification_deliveries "
                "ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(row) for row in rows]

    @staticmethod
    def _consecutive_count(
        connection: sqlite3.Connection, monitor_id: int, success: bool
    ) -> int:
        rows = connection.execute(
            "SELECT success FROM check_results WHERE monitor_id = ? "
            "ORDER BY id DESC LIMIT 1000",
            (monitor_id,),
        ).fetchall()
        count = 0
        for row in rows:
            if bool(row["success"]) != success:
                break
            count += 1
        return count

    def recent_results(self, monitor_id: int, limit: int = 20) -> list[CheckResult]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM check_results WHERE monitor_id = ? "
                "ORDER BY id DESC LIMIT ?",
                (monitor_id, limit),
            ).fetchall()
        return [self._result(row) for row in rows]

    def summaries(self) -> list[MonitorSummary]:
        summaries: list[MonitorSummary] = []
        with self._connect() as connection:
            monitors = connection.execute("SELECT * FROM monitors ORDER BY id").fetchall()
            for row in monitors:
                monitor = self._monitor(row)
                latest = connection.execute(
                    "SELECT * FROM check_results WHERE monitor_id = ? ORDER BY id DESC LIMIT 1",
                    (monitor.id,),
                ).fetchone()
                stats = connection.execute(
                    "SELECT COUNT(*) AS total, SUM(success) AS successful "
                    "FROM check_results WHERE monitor_id = ?",
                    (monitor.id,),
                ).fetchone()
                incident = connection.execute(
                    "SELECT 1 FROM incidents WHERE monitor_id = ? AND resolved_at IS NULL LIMIT 1",
                    (monitor.id,),
                ).fetchone()
                total = stats["total"]
                uptime = (stats["successful"] or 0) * 100 / total if total else None
                summaries.append(
                    MonitorSummary(
                        monitor=monitor,
                        last_result=self._result(latest) if latest else None,
                        uptime_percentage=uptime,
                        open_incident=incident is not None,
                    )
                )
        return summaries

    def open_incidents(self) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                """SELECT incidents.*, monitors.name, monitors.url
                FROM incidents JOIN monitors ON monitors.id = incidents.monitor_id
                WHERE incidents.resolved_at IS NULL ORDER BY incidents.opened_at DESC"""
            ).fetchall()
        return [dict(row) for row in rows]
