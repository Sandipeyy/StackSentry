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
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS check_results (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    monitor_id INTEGER NOT NULL REFERENCES monitors(id) ON DELETE CASCADE,
                    checked_at TEXT NOT NULL,
                    success INTEGER NOT NULL,
                    status_code INTEGER,
                    response_time_ms REAL NOT NULL,
                    error TEXT,
                    final_url TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_results_monitor_checked
                    ON check_results(monitor_id, checked_at DESC);
                CREATE TABLE IF NOT EXISTS incidents (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    monitor_id INTEGER NOT NULL REFERENCES monitors(id) ON DELETE CASCADE,
                    opened_at TEXT NOT NULL,
                    resolved_at TEXT,
                    reason TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_incidents_open
                    ON incidents(monitor_id, resolved_at);
                """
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
    ) -> Monitor:
        with self._connect() as connection:
            cursor = connection.execute(
                """INSERT INTO monitors
                (name, url, interval_seconds, timeout_seconds, expected_status_codes,
                 keyword, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    name,
                    url,
                    interval_seconds,
                    timeout_seconds,
                    json.dumps(expected_status_codes),
                    keyword,
                    created_at,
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

    def record_result(self, result: CheckResult) -> None:
        with self._connect() as connection:
            connection.execute(
                """INSERT INTO check_results
                (monitor_id, checked_at, success, status_code, response_time_ms, error, final_url)
                VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    result.monitor_id,
                    result.checked_at,
                    int(result.success),
                    result.status_code,
                    result.response_time_ms,
                    result.error,
                    result.final_url,
                ),
            )
            open_incident = connection.execute(
                "SELECT id FROM incidents WHERE monitor_id = ? AND resolved_at IS NULL "
                "ORDER BY id DESC LIMIT 1",
                (result.monitor_id,),
            ).fetchone()
            if not result.success and open_incident is None:
                connection.execute(
                    "INSERT INTO incidents (monitor_id, opened_at, reason) VALUES (?, ?, ?)",
                    (result.monitor_id, result.checked_at, result.error or "Check failed"),
                )
            elif result.success and open_incident is not None:
                connection.execute(
                    "UPDATE incidents SET resolved_at = ? WHERE id = ?",
                    (result.checked_at, open_incident["id"]),
                )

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
