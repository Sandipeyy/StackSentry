"""Domain models shared by the monitoring engine and storage layer."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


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
    failure_threshold: int = 1
    recovery_threshold: int = 1
    retries: int = 0
    retry_delay_seconds: float = 1.0
    monitor_type: str = "http"
    target_config: dict[str, Any] = field(default_factory=dict)
    last_heartbeat_at: str | None = None


@dataclass(frozen=True, slots=True)
class CheckResult:
    monitor_id: int
    checked_at: str
    success: bool
    status_code: int | None
    response_time_ms: float
    error: str | None
    final_url: str
    failure_type: str | None = None


@dataclass(frozen=True, slots=True)
class MonitorSummary:
    monitor: Monitor
    last_result: CheckResult | None
    uptime_percentage: float | None
    open_incident: bool
