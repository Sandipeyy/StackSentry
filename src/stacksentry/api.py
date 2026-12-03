"""HTTP API for managing a StackSentry installation."""

from __future__ import annotations

import asyncio
import hmac
import ipaddress
import os
import sqlite3
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Query, status
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from stacksentry import __version__
from stacksentry.config import database_path, max_concurrent_checks
from stacksentry.models import Monitor
from stacksentry.security import UnsafeTargetError, validate_target_url
from stacksentry.service import MonitoringService
from stacksentry.storage import Storage


class MonitorCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    name: str = Field(min_length=1, max_length=100)
    url: str | None = Field(default=None, max_length=2048)
    monitor_type: str = Field(default="http", pattern="^(http|dns|tcp|tls|heartbeat)$")
    target_port: int | None = Field(default=None, ge=1, le=65535)
    expected_ip: str | None = Field(default=None, max_length=45)
    heartbeat_timeout_seconds: int | None = Field(default=None, ge=10, le=604800)
    interval_seconds: int = Field(default=60, ge=10, le=86400)
    timeout_seconds: float = Field(default=10.0, gt=0, le=60)
    expected_status_codes: list[int] = Field(default_factory=lambda: [200], min_length=1)
    keyword: str | None = Field(default=None, max_length=500)
    failure_threshold: int = Field(default=1, ge=1, le=20)
    recovery_threshold: int = Field(default=1, ge=1, le=20)
    retries: int = Field(default=0, ge=0, le=5)
    retry_delay_seconds: float = Field(default=1.0, ge=0, le=30)



class StatusPageCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    title: str = Field(min_length=1, max_length=100)
    slug: str = Field(min_length=3, max_length=60, pattern="^[a-z0-9]+(?:-[a-z0-9]+)*$")
    description: str = Field(default="", max_length=500)
    monitor_ids: list[int] = Field(min_length=1, max_length=100)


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
    monitor_type: str
    target_config: dict
    last_heartbeat_at: str | None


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
        monitor_type=monitor.monitor_type,
        target_config=monitor.target_config,
        last_heartbeat_at=monitor.last_heartbeat_at,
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

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        scheduler_task = None
        if os.environ.get("STACKSENTRY_RUN_SCHEDULER", "").lower() in {"1", "true", "yes"}:
            try:
                concurrency = max_concurrent_checks()
            except ValueError as exc:
                raise RuntimeError(str(exc)) from exc
            scheduler = MonitoringService(store, max_concurrency=concurrency)
            scheduler_task = asyncio.create_task(
                scheduler.run_forever(), name="stacksentry-scheduler"
            )
        try:
            yield
        finally:
            if scheduler_task is not None:
                scheduler_task.cancel()
                try:
                    await scheduler_task
                except asyncio.CancelledError:
                    pass

    application = FastAPI(
        title="StackSentry API",
        description="Manage monitors, check history and incidents.",
        version=__version__,
        lifespan=lifespan,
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

    @application.get("/health", include_in_schema=False)
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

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
        target_config: dict = {}
        if payload.monitor_type == "http":
            if not payload.url:
                raise HTTPException(status_code=422, detail="An HTTP or HTTPS URL is required")
            try:
                safe_url = validate_target_url(payload.url)
            except UnsafeTargetError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
        elif payload.monitor_type == "heartbeat":
            safe_url = f"heartbeat://{payload.name.strip()}"
            target_config["heartbeat_timeout_seconds"] = (
                payload.heartbeat_timeout_seconds or payload.interval_seconds * 2
            )
        else:
            host = (payload.url or "").strip().rstrip(".").lower()
            if not host or len(host) > 253 or "://" in host or "/" in host:
                raise HTTPException(
                    status_code=422, detail="Provide a hostname or public IP address"
                )
            safe_url = host
            if payload.monitor_type in {"tcp", "tls"}:
                if payload.target_port is None:
                    raise HTTPException(status_code=422, detail="A target_port is required")
                target_config["port"] = payload.target_port
            if payload.monitor_type == "dns" and payload.expected_ip:
                try:
                    expected = ipaddress.ip_address(payload.expected_ip)
                except ValueError as exc:
                    raise HTTPException(
                        status_code=422, detail="expected_ip must be a valid IP address"
                    ) from exc
                if not expected.is_global:
                    raise HTTPException(
                        status_code=422, detail="expected_ip must be a public IP address"
                    )
                target_config["expected_ip"] = str(expected)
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
                monitor_type=payload.monitor_type,
                target_config=target_config,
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

    @application.post("/api/v1/monitors/{monitor_id}/heartbeat", dependencies=auth)
    def receive_heartbeat(monitor_id: int) -> dict:
        received_at = datetime.now(UTC).isoformat(timespec="seconds")
        if not store.record_heartbeat(monitor_id, received_at):
            raise HTTPException(status_code=404, detail="Heartbeat monitor not found")
        return {"monitor_id": monitor_id, "received_at": received_at}


    @application.get("/status/{slug}")
    def public_status_page(slug: str) -> dict:
        data = store.get_status_page(slug)
        if data is None:
            raise HTTPException(status_code=404, detail="Status page not found")
        monitors = []
        for monitor in data["monitors"]:
            state = (
                "paused" if not monitor["enabled"]
                else "pending" if monitor["success"] is None
                else "operational" if monitor["success"] else "degraded"
            )
            monitors.append({
                "id": monitor["id"], "name": monitor["name"],
                "type": monitor["monitor_type"], "status": state,
                "last_checked_at": monitor["checked_at"],
                "response_time_ms": monitor["response_time_ms"],
                "incident": (
                    {"opened_at": monitor["opened_at"], "reason": monitor["reason"]}
                    if monitor["opened_at"] else None
                ),
            })
        overall = (
            "degraded" if any(m["status"] == "degraded" for m in monitors)
            else "operational" if monitors and all(m["status"] == "operational" for m in monitors)
            else "unknown"
        )
        return {"title": data["page"]["title"], "description": data["page"]["description"],
                "slug": data["page"]["slug"], "overall_status": overall, "monitors": monitors}

    @application.get("/api/v1/status-pages", dependencies=auth)
    def list_status_pages() -> list[dict]:
        return store.list_status_pages()

    @application.post(
        "/api/v1/status-pages",
        status_code=status.HTTP_201_CREATED,
        dependencies=auth,
    )
    def create_status_page(payload: StatusPageCreate) -> dict:
        if len(set(payload.monitor_ids)) != len(payload.monitor_ids):
            raise HTTPException(status_code=422, detail="Monitor IDs must be unique")
        for monitor_id in payload.monitor_ids:
            if store.get_monitor(monitor_id) is None:
                raise HTTPException(status_code=422, detail=f"Monitor {monitor_id} does not exist")
        try:
            return store.create_status_page(
                title=payload.title, slug=payload.slug, description=payload.description,
                monitor_ids=payload.monitor_ids,
                created_at=datetime.now(UTC).isoformat(timespec="seconds"),
            )
        except sqlite3.IntegrityError as exc:
            raise HTTPException(
                status_code=409,
                detail="A status page with this slug already exists",
            ) from exc

    @application.delete(
        "/api/v1/status-pages/{page_id}",
        status_code=status.HTTP_204_NO_CONTENT,
        dependencies=auth,
    )
    def delete_status_page(page_id: int) -> None:
        if not store.delete_status_page(page_id):
            raise HTTPException(status_code=404, detail="Status page not found")

    @application.get("/api/v1/notifications/deliveries", dependencies=auth)
    def notification_deliveries(
        limit: int = Query(default=50, ge=1, le=500),
    ) -> list[dict]:
        return store.recent_notification_deliveries(limit)

    dashboard_dir = Path(
        os.environ.get(
            "STACKSENTRY_DASHBOARD_DIR",
            Path(__file__).resolve().parents[2] / "web" / "dist",
        )
    )
    if (dashboard_dir / "index.html").is_file():
        application.mount(
            "/",
            StaticFiles(directory=dashboard_dir, html=True),
            name="dashboard",
        )

    return application


app = create_app()
