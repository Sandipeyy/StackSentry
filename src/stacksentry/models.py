"""Domain models shared by the monitoring engine and storage layer."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Monitor:
    id: int
    name: str
    url: str
    interval_seconds: int
    timeout_seconds: float
    expected_status_codes: tuple[int, ...]
    keyword: str | None
    enabled: bool


@dataclass(frozen=True, slots=True)
class CheckResult:
    monitor_id: int
    checked_at: str
    success: bool
    status_code: int | None
    response_time_ms: float
    error: str | None
    final_url: str


@dataclass(frozen=True, slots=True)
class MonitorSummary:
    monitor: Monitor
    last_result: CheckResult | None
    uptime_percentage: float | None
    open_incident: bool
