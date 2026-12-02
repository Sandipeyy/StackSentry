"""HTTP API for managing a StackSentry installation."""

from __future__ import annotations

import hmac
import os
import sqlite3
from datetime import UTC, datetime

from fastapi import Depends, FastAPI, Header, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field

from stacksentry import __version__
from stacksentry.config import database_path
from stacksentry.models import Monitor
from stacksentry.security import UnsafeTargetError, validate_target_url
from stacksentry.service import MonitoringService
from stacksentry.storage import Storage


class MonitorCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    name: str = Field(min_length=1, max_length=100)
    url: str = Field(min_length=1, max_length=2048)
    interval_seconds: int = Field(default=60, ge=10, le=86400)
    timeout_seconds: float = Field(default=10.0, gt=0, le=60)
    expected_status_codes: list[int] = Field(default_factory=lambda: [200], min_length=1)
    keyword: str | None = Field(default=None, max_length=500)
    failure_threshold: int = Field(default=1, ge=1, le=20)
    recovery_threshold: int = Field(default=1, ge=1, le=20)
    retries: int = Field(default=0, ge=0, le=5)
    retry_delay_seconds: float = Field(default=1.0, ge=0, le=30)


class MonitorView(BaseModel):
    id: int
    name: str
    url: str
    interval_seconds: int
    timeout_seconds: float
    expected_status_codes: list[int]
    keyword: str | None
    enabled: bool
    failure_threshold: int
    recovery_threshold: int
    retries: int
    retry_delay_seconds: float


def _monitor_view(monitor: Monitor) -> MonitorView:
    return MonitorView(
        id=monitor.id,
        name=monitor.name,
        url=monitor.url,
        interval_seconds=monitor.interval_seconds,
        timeout_seconds=monitor.timeout_seconds,
        expected_status_codes=list(monitor.expected_status_codes),
        keyword=monitor.keyword,
        enabled=monitor.enabled,
        failure_threshold=monitor.failure_threshold,
        recovery_threshold=monitor.recovery_threshold,
        retries=monitor.retries,
        retry_delay_seconds=monitor.retry_delay_seconds,
    )


def _result_view(result) -> dict:
    return {
        "monitor_id": result.monitor_id,
        "checked_at": result.checked_at,
        "success": result.success,
        "status_code": result.status_code,
        "response_time_ms": result.response_time_ms,
        "error": result.error,
        "failure_type": result.failure_type,
        "final_url": result.final_url,
    }


def create_app(
    storage: Storage | None = None,
    *,
    api_key: str | None = None,
) -> FastAPI:
    """Build the API application, optionally using injected storage and credentials."""
    store = storage or Storage(database_path())
    configured_key = api_key if api_key is not None else os.environ.get("STACKSENTRY_API_KEY")

    application = FastAPI(
        title="StackSentry API",
        description="Manage monitors, check history and incidents.",
        version=__version__,
    )

    def require_api_key(x_api_key: str | None = Header(default=None)) -> None:
        if not configured_key:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="API authentication is not configured",
            )
        if not x_api_key or not hmac.compare_digest(x_api_key, configured_key):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or missing API key",
                headers={"WWW-Authenticate": "ApiKey"},
            )

    auth = [Depends(require_api_key)]

    @application.get("/api/v1/monitors", dependencies=auth)
    def list_monitors() -> list[MonitorView]:
        return [_monitor_view(monitor) for monitor in store.list_monitors()]

    @application.post(
        "/api/v1/monitors",
        response_model=MonitorView,
        status_code=status.HTTP_201_CREATED,
        dependencies=auth,
    )
    def create_monitor(payload: MonitorCreate) -> MonitorView:
        if not payload.name.strip():
            raise HTTPException(status_code=422, detail="Monitor name cannot be blank")
        if any(code < 100 or code > 599 for code in payload.expected_status_codes):
            raise HTTPException(
                status_code=422,
                detail="Expected status codes must be between 100 and 599",
            )
        try:
            safe_url = validate_target_url(payload.url)
        except UnsafeTargetError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        try:
            monitor = store.add_monitor(
                name=payload.name,
                url=safe_url,
                interval_seconds=payload.interval_seconds,
                timeout_seconds=payload.timeout_seconds,
                expected_status_codes=tuple(sorted(set(payload.expected_status_codes))),
                keyword=payload.keyword,
                created_at=datetime.now(UTC).isoformat(timespec="seconds"),
                failure_threshold=payload.failure_threshold,
                recovery_threshold=payload.recovery_threshold,
                retries=payload.retries,
                retry_delay_seconds=payload.retry_delay_seconds,
            )
        except sqlite3.IntegrityError as exc:
            raise HTTPException(
                status_code=409, detail="A monitor with this name already exists"
            ) from exc
        return _monitor_view(monitor)

    @application.get("/api/v1/monitors/{monitor_id}", dependencies=auth)
    def get_monitor(monitor_id: int) -> MonitorView:
        monitor = store.get_monitor(monitor_id)
        if monitor is None:
            raise HTTPException(status_code=404, detail="Monitor not found")
        return _monitor_view(monitor)

    @application.delete(
        "/api/v1/monitors/{monitor_id}",
        status_code=status.HTTP_204_NO_CONTENT,
        dependencies=auth,
    )
    def delete_monitor(monitor_id: int) -> None:
        if not store.remove_monitor(monitor_id):
            raise HTTPException(status_code=404, detail="Monitor not found")

    @application.post("/api/v1/monitors/{monitor_id}/check", dependencies=auth)
    async def run_check(monitor_id: int) -> dict:
        try:
            result = await MonitoringService(store).check(monitor_id)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail="Monitor not found") from exc
        return _result_view(result)

    @application.get("/api/v1/monitors/{monitor_id}/history", dependencies=auth)
    def monitor_history(
        monitor_id: int,
        limit: int = Query(default=50, ge=1, le=500),
    ) -> list[dict]:
        if store.get_monitor(monitor_id) is None:
            raise HTTPException(status_code=404, detail="Monitor not found")
        return [_result_view(result) for result in store.recent_results(monitor_id, limit)]

    @application.get("/api/v1/incidents/open", dependencies=auth)
    def open_incidents() -> list[dict]:
        return store.open_incidents()

    @application.get("/api/v1/notifications/deliveries", dependencies=auth)
    def notification_deliveries(
        limit: int = Query(default=50, ge=1, le=500),
    ) -> list[dict]:
        return store.recent_notification_deliveries(limit)

    return application


app = create_app()
