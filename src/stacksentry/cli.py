"""Command-line interface for StackSentry Core."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import typer
from rich.console import Console
from rich.table import Table

from stacksentry import __version__
from stacksentry.config import database_path, max_concurrent_checks, validate_configuration
from stacksentry.security import UnsafeTargetError, validate_target_url
from stacksentry.service import MonitoringService
from stacksentry.storage import Storage

app = typer.Typer(
    name="stacksentry",
    help="Open-source website and API monitoring for developers.",
    no_args_is_help=True,
    add_completion=False,
)
console = Console()


def _storage() -> Storage:
    return Storage(database_path())


def _parse_status_codes(value: str) -> tuple[int, ...]:
    try:
        codes = tuple(sorted({int(part.strip()) for part in value.split(",") if part.strip()}))
    except ValueError as exc:
        message = "Use comma-separated HTTP status codes, for example 200,204"
        raise typer.BadParameter(message) from exc
    if not codes or any(code < 100 or code > 599 for code in codes):
        raise typer.BadParameter("Status codes must be between 100 and 599")
    return codes


@app.callback()
def main() -> None:
    """StackSentry command-line tools."""


@app.command()
def version() -> None:
    """Print the installed StackSentry version."""
    console.print(f"StackSentry {__version__}")


@app.command("config-check")
def config_check() -> None:
    """Validate runtime configuration without printing secret values."""
    errors = validate_configuration()
    if errors:
        for error in errors:
            console.print(f"[red]ERROR[/red] {error}")
        raise typer.Exit(code=1)
    console.print("[green]Configuration is valid.[/green]")


@app.command()
def init() -> None:
    """Create the local database and required tables."""
    store = _storage()
    console.print(f"[green]Initialized[/green] database: {store.database_path}")


@app.command()
def add(
    name: str = typer.Argument(..., help="Unique name for this monitor."),
    url: str = typer.Argument(..., help="Public HTTP or HTTPS URL to monitor."),
    interval: int = typer.Option(60, min=10, help="Check interval in seconds (minimum 10)."),
    timeout: float = typer.Option(10.0, min=1.0, max=60.0, help="Request timeout in seconds."),
    expected_status: str = typer.Option("200", help="Comma-separated accepted HTTP status codes."),
    keyword: str | None = typer.Option(
        None, help="Optional text that must appear in the response."
    ),
    failure_threshold: int = typer.Option(
        1, min=1, max=20, help="Consecutive failures required to open an incident."
    ),
    recovery_threshold: int = typer.Option(
        1, min=1, max=20, help="Consecutive successes required to resolve an incident."
    ),
    retries: int = typer.Option(0, min=0, max=5, help="Retries for transient failures."),
    retry_delay: float = typer.Option(
        1.0, min=0.0, max=30.0, help="Delay between retries in seconds."
    ),
    monitor_type: str = typer.Option(
        "http", "--type", help="Monitor type: http, dns, tcp, tls or heartbeat."
    ),
    target_port: int | None = typer.Option(
        None, "--port", min=1, max=65535, help="TCP/TLS target port."
    ),
    expected_ip: str | None = typer.Option(
        None, "--expected-ip", help="Expected public IP for DNS checks."
    ),
    heartbeat_timeout: int | None = typer.Option(
        None, "--heartbeat-timeout", min=10, help="Maximum heartbeat age in seconds."
    ),
) -> None:
    """Add an HTTP, DNS, TCP, TLS or heartbeat monitor."""
    if not name.strip() or len(name) > 100:
        raise typer.BadParameter("Name must contain 1–100 characters")
    if monitor_type not in {"http", "dns", "tcp", "tls", "heartbeat"}:
        raise typer.BadParameter("Type must be http, dns, tcp, tls or heartbeat")
    target_config: dict = {}
    if monitor_type == "http":
        try:
            safe_url = validate_target_url(url)
        except UnsafeTargetError as exc:
            raise typer.BadParameter(str(exc)) from exc
    elif monitor_type == "heartbeat":
        safe_url = f"heartbeat://{name.strip()}"
        target_config["heartbeat_timeout_seconds"] = heartbeat_timeout or interval * 2
    else:
        safe_url = url.strip().rstrip(".").lower()
        if not safe_url or "://" in safe_url or "/" in safe_url:
            raise typer.BadParameter("Provide a hostname or public IP address")
        if monitor_type in {"tcp", "tls"}:
            if target_port is None:
                raise typer.BadParameter("--port is required for TCP and TLS monitors")
            target_config["port"] = target_port
        if monitor_type == "dns" and expected_ip:
            target_config["expected_ip"] = expected_ip
    monitor = _storage().add_monitor(
        name=name.strip(),
        url=safe_url,
        interval_seconds=interval,
        timeout_seconds=timeout,
        expected_status_codes=_parse_status_codes(expected_status),
        keyword=keyword,
        created_at=datetime.now(UTC).isoformat(timespec="seconds"),
        failure_threshold=failure_threshold,
        recovery_threshold=recovery_threshold,
        retries=retries,
        retry_delay_seconds=retry_delay,
        monitor_type=monitor_type,
        target_config=target_config,
    )
    console.print(f"[green]Added monitor #{monitor.id}[/green] {monitor.name} → {monitor.url}")


@app.command("list")
def list_monitors() -> None:
    """List configured monitors and their latest state."""
    table = Table(title="StackSentry monitors")
    table.add_column("ID", justify="right")
    table.add_column("Name")
    table.add_column("URL", overflow="fold")
    table.add_column("Last check")
    table.add_column("Uptime", justify="right")
    table.add_column("Incident")
    table.add_column("Enabled")
    for summary in _storage().summaries():
        result = summary.last_result
        state = "UP" if result and result.success else "DOWN" if result else "PENDING"
        uptime = (
            f"{summary.uptime_percentage:.2f}%"
            if summary.uptime_percentage is not None
            else "—"
        )
        table.add_row(
            str(summary.monitor.id),
            summary.monitor.name,
            summary.monitor.url,
            state,
            uptime,
            "OPEN" if summary.open_incident else "—",
            "YES" if summary.monitor.enabled else "NO",
        )
    console.print(table)


def _set_monitor_state(monitor_id: int, enabled: bool) -> None:
    action = "enabled" if enabled else "paused"
    if _storage().set_monitor_enabled(monitor_id, enabled):
        console.print(f"[green]Monitor #{monitor_id} {action}.[/green]")
    else:
        raise typer.BadParameter(f"Monitor {monitor_id} does not exist")


@app.command()
def enable(monitor_id: int = typer.Argument(..., min=1)) -> None:
    """Enable a paused monitor."""
    _set_monitor_state(monitor_id, True)


@app.command()
def disable(monitor_id: int = typer.Argument(..., min=1)) -> None:
    """Pause a monitor without deleting its history."""
    _set_monitor_state(monitor_id, False)


@app.command()
def check(monitor_id: int = typer.Argument(..., min=1)) -> None:
    """Run one immediate check for a monitor."""
    result = asyncio.run(MonitoringService(_storage()).check(monitor_id))
    color = "green" if result.success else "red"
    status = str(result.status_code) if result.status_code is not None else "no response"
    console.print(
        f"[{color}]{'UP' if result.success else 'DOWN'}[/{color}] "
        f"HTTP {status} · {result.response_time_ms:.2f} ms"
    )
    if result.error:
        console.print(f"[red]{result.error}[/red]")
    if result.failure_type:
        console.print(f"Failure type: {result.failure_type}")


@app.command()
def run() -> None:
    """Start continuous monitoring for all enabled monitors."""
    try:
        concurrency = max_concurrent_checks()
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc
    console.print(
        "[green]StackSentry monitoring started.[/green] "
        f"Concurrency limit: {concurrency}. Press Ctrl+C to stop."
    )
    try:
        asyncio.run(MonitoringService(_storage(), max_concurrency=concurrency).run_forever())
    except KeyboardInterrupt:
        console.print("Monitoring stopped.")


@app.command()
def history(
    monitor_id: int = typer.Argument(..., min=1),
    limit: int = typer.Option(20, min=1, max=500),
) -> None:
    """Show recent check history for a monitor."""
    results = _storage().recent_results(monitor_id, limit)
    table = Table(title=f"Recent checks for monitor #{monitor_id}")
    table.add_column("Checked at")
    table.add_column("Result")
    table.add_column("HTTP", justify="right")
    table.add_column("Latency", justify="right")
    table.add_column("Failure type")
    table.add_column("Error", overflow="fold")
    for result in results:
        table.add_row(
            result.checked_at,
            "UP" if result.success else "DOWN",
            str(result.status_code or "—"),
            f"{result.response_time_ms:.2f} ms",
            result.failure_type or "—",
            result.error or "—",
        )
    console.print(table)


@app.command()
def remove(
    monitor_id: int = typer.Argument(..., min=1),
    yes: bool = typer.Option(False, "--yes", "-y", help="Skip confirmation."),
) -> None:
    """Remove a monitor and its associated history."""
    if not yes:
        typer.confirm(f"Remove monitor #{monitor_id} and its history?", abort=True)
    if _storage().remove_monitor(monitor_id):
        console.print(f"[green]Removed monitor #{monitor_id}.[/green]")
    else:
        raise typer.BadParameter(f"Monitor {monitor_id} does not exist")



@app.command()
def serve(
    host: str = typer.Option("127.0.0.1", help="Interface to bind the API server to."),
    port: int = typer.Option(8000, min=1, max=65535, help="TCP port for the API server."),
) -> None:
    """Validate configuration and start the authenticated REST API."""
    import uvicorn

    errors = validate_configuration()
    if errors:
        for error in errors:
            console.print(f"[red]ERROR[/red] {error}")
        raise typer.Exit(code=1)

    console.print(
        f"[green]StackSentry API listening on http://{host}:{port}[/green]"
    )
    uvicorn.run("stacksentry.api:app", host=host, port=port, factory=False)
