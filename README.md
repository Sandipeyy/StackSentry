# StackSentry

**Open-source website and API monitoring for developers.**

StackSentry is a self-hosted monitoring engine for public HTTP and HTTPS endpoints, DNS records, TCP services, TLS certificates and scheduled-job heartbeats. It records response history, measures uptime, and tracks incidents without turning every short-lived network hiccup into an outage.

> Development status: pre-release. Version `0.9.0` is not a stable release; deployment and live notification verification are still pending.

## What works today

- HTTP and HTTPS GET checks
- DNS resolution checks with optional expected-IP validation
- TCP port reachability checks
- TLS handshake, certificate-chain and expiry checks
- Push heartbeat monitors for scheduled jobs, with a configurable grace period
- Configurable intervals, timeouts, accepted status codes and response keywords
- Per-monitor failure and recovery thresholds
- Bounded retries for transient network failures and selected HTTP responses
- Failure classification for timeouts, DNS, connection, HTTP status and keyword checks
- SQLite persistence for monitors, check history and incidents
- Uptime calculation, incident tracking and monitor enable/pause controls
- Bounded scheduler concurrency
- CLI commands for monitor management, immediate checks, history and continuous monitoring
- Authenticated REST API for monitor management, checks, history and open incidents
- React and TypeScript dashboard for monitor status, active incidents and manual checks
- Incident-opened and incident-resolved notifications via HTTPS webhooks, Discord and SMTP email
- Persistent notification delivery history with bounded retries
- Initial SSRF protections, redirect validation and response-body limits

## Requirements

- Python 3.11 or newer
- Network access to the public endpoints you intend to monitor

## Docker deployment

Docker Compose is the recommended way to run StackSentry. The production image builds the React dashboard and serves it from the same FastAPI process, so the API and dashboard share one origin.

1. Clone the repository and create the environment file:

   ```bash
   git clone https://github.com/Sandipeyy/StackSentry.git
   cd StackSentry
   cp .env.example .env
   ```

2. Generate a private API key and put it in `.env`:

   ```bash
   python -c 'import secrets; print(secrets.token_urlsafe(48))'
   ```

   Replace the example value of `STACKSENTRY_API_KEY` with the generated value. Do not commit `.env`.

3. Build and start StackSentry:

   ```bash
   docker compose up -d --build
   ```

   Open `http://localhost:8000`. The dashboard and API are served by the same container. Enter the API key you configured in `.env` when the dashboard asks you to connect; the browser does not read the server's environment variables.

Useful operations:

```bash
docker compose logs -f stacksentry
docker compose ps
docker compose down
```

The named `stacksentry-data` volume stores the SQLite database at `/data/stacksentry.db` and survives container recreation and `docker compose down`. Removing the volume is destructive: `docker compose down -v` deletes monitoring history, monitors, incidents, status pages and notification delivery records. Back up the database before upgrades or host maintenance.

The container runs as an unprivileged user. The published port is bound to `127.0.0.1` by default; change `STACKSENTRY_BIND_ADDRESS` only when you intentionally need access from another interface. For remote access, put the service behind a trusted HTTPS reverse proxy and keep the dashboard/API private. The shared API key is an operator credential, not multi-user authentication.

The container starts both the API and the periodic monitoring scheduler. The scheduler runs inside the API process and is stopped cleanly during application shutdown. The health endpoint `/health` is unauthenticated and intended for container orchestration checks. It returns only service status and the running version.

Configuration for notifications and scheduler concurrency can be added to the same `.env` file. See [Incident notifications](#incident-notifications) and [Scheduler concurrency](#scheduler-concurrency).

## Render testing deployment

The repository includes a temporary Render Blueprint in `render.yaml`. It creates a Docker-based web service from the `dashboard-redesign` branch, generates a private API key, enables the monitoring scheduler and checks the public `/health` endpoint. Automatic deploys are disabled so changes are not published unexpectedly.

To use it, open the Render Dashboard, choose **New → Blueprint**, connect this repository, select the `dashboard-redesign` branch and review the service before applying it. Keep the generated `STACKSENTRY_API_KEY` private. The service listens on Render's assigned `PORT` and serves both the dashboard and API from the same origin.

**This free service is for temporary functional testing only, not production data.** Render Free services sleep after inactivity and use an ephemeral filesystem; StackSentry's SQLite database can be lost when the service sleeps, restarts or redeploys. Free services cannot attach persistent disks. Free Render services also block outbound SMTP ports 25, 465 and 587, so Gmail SMTP delivery cannot be tested from this free instance. HTTPS Discord webhooks and generic HTTPS webhooks can be tested. Do not store important monitor history in this temporary environment.

For durable testing or production, choose a hosting/database arrangement with persistent storage before relying on monitoring history. StackSentry currently uses SQLite; PostgreSQL support is not implemented yet.

## Install from source

```bash
git clone https://github.com/Sandipeyy/StackSentry.git
cd StackSentry
python -m venv .venv

# Linux / macOS
source .venv/bin/activate

# Windows PowerShell
# .venv\Scripts\Activate.ps1

python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
```

## Quick start

```bash
stacksentry init
stacksentry add homepage https://example.com --interval 60
stacksentry list
stacksentry check 1
stacksentry history 1
stacksentry run
```

The default database location is `~/.local/share/stacksentry/stacksentry.db`. Set `STACKSENTRY_DB` to use another path.

## REST API

The API shares the same SQLite database and monitoring service as the CLI. It does not run a separate monitoring engine.

Set a long, random API key before starting the server:

```bash
export STACKSENTRY_API_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(48))')"
stacksentry serve --host 127.0.0.1 --port 8000
```

On Windows PowerShell, set the variable with `$env:STACKSENTRY_API_KEY = "..."`.

Every API route requires the `X-API-Key` header. If the key is missing from the environment, protected routes return `503`; missing or incorrect request credentials return `401`.

Interactive API documentation is available at `/docs` while the server is running.

### Endpoints

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/api/v1/monitors` | List monitors |
| POST | `/api/v1/monitors` | Create a monitor |
| GET | `/api/v1/monitors/{id}` | Read monitor configuration |
| DELETE | `/api/v1/monitors/{id}` | Remove a monitor and its history |
| POST | `/api/v1/monitors/{id}/check` | Run an immediate check |
| POST | `/api/v1/monitors/{id}/heartbeat` | Record a heartbeat for a heartbeat monitor |
| GET | `/api/v1/monitors/{id}/history` | Read recent check results |
| GET | `/api/v1/incidents/open` | List open incidents |
| GET | `/api/v1/notifications/deliveries` | List recent notification deliveries |
| GET | `/api/v1/status-pages` | List configured status pages |
| POST | `/api/v1/status-pages` | Create a public status page |
| DELETE | `/api/v1/status-pages/{id}` | Delete a status page |
| GET | `/status/{slug}` | Public status page data, no API key |

Example request:

```bash
curl http://127.0.0.1:8000/api/v1/monitors \
  -H "X-API-Key: $STACKSENTRY_API_KEY"
```

Monitor creation accepts `monitor_type` (`http`, `dns`, `tcp`, `tls` or `heartbeat`), plus `target_port` for TCP/TLS, `expected_ip` for DNS and `heartbeat_timeout_seconds` for heartbeat monitors. HTTP monitor creation also accepts fields such as `name`, `url`, `interval_seconds`, `timeout_seconds`, `expected_status_codes`, `keyword`, `failure_threshold`, `recovery_threshold`, `retries` and `retry_delay_seconds`. Unknown fields are rejected.

The API key is supplied by the operator through the environment; StackSentry does not store or return it. Use HTTPS or a trusted reverse proxy when accessing the API over a network. Do not expose the dashboard or API directly to the public internet.

## Advanced monitor types

Create DNS, TCP and TLS monitors with the same API or dashboard workflow as HTTP monitors. DNS checks verify public address resolution and can optionally require a specific public IP. TCP checks attempt a connection to the configured public host and port. TLS checks perform a certificate-verified TLS handshake and report certificate expiry.

Heartbeat monitors are push-based. Create one with `monitor_type` set to `heartbeat` and optionally set `heartbeat_timeout_seconds`. Your scheduled job must send an authenticated `POST /api/v1/monitors/{id}/heartbeat` request at its expected cadence. The request uses the same `X-API-Key` header as the rest of the API. StackSentry marks the monitor down when no heartbeat has arrived within the configured grace period. Keep the API private and do not expose the shared API key in client-side code.

CLI examples:

```bash
stacksentry add public-dns example.com --type dns --expected-ip 1.1.1.1
stacksentry add database-port db.example.net --type tcp --port 5432
stacksentry add website-tls example.com --type tls --port 443
stacksentry add nightly-backup ignored --type heartbeat --heartbeat-timeout 900
```

For a heartbeat monitor, the positional target is only a placeholder; the monitor name identifies the job.

## Web dashboard

The dashboard lives in `web/` and is built separately from the Python package. It uses the existing REST API; it does not contain a second monitoring implementation.

Start the API in one terminal:

```bash
export STACKSENTRY_API_KEY="your-long-random-secret"
stacksentry serve --host 127.0.0.1 --port 8000
```

In another terminal, start the dashboard:

```bash
cd web
npm install
npm run dev
```

Open `http://localhost:5173`. The dashboard asks for the API key when connecting. The key is kept in the current page's memory and is cleared when you disconnect or reload; it is not written to local storage. Vite forwards API requests to the local server on port 8000.

For deployment, build the frontend with `npm run build` inside `web/` and serve `web/dist` behind the same trusted HTTPS reverse proxy as the API. Route `/api/` to the StackSentry API and the remaining paths to the dashboard. The shared API key is an operator credential, not a multi-user login system. Keep the dashboard private and do not expose it to untrusted users.

## Public status pages

Create read-only public status pages from selected monitors. Public responses contain only monitor names, types, health states, latest check times, response times and active incident summaries. They never include monitor URLs, target configuration, API credentials or notification settings.

Create a page through the authenticated API:

```bash
curl -X POST http://127.0.0.1:8000/api/v1/status-pages \
  -H "X-API-Key: $STACKSENTRY_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"title":"Production status","slug":"production","description":"Live service health.","monitor_ids":[1,2]}'
```

Open the public JSON status resource at `/status/production`. Manage pages with `GET /api/v1/status-pages` and `DELETE /api/v1/status-pages/{id}`. Slugs are lowercase URL-safe identifiers and unique. Deleting a page does not delete its monitors or history. Keep management routes and the operator dashboard private behind HTTPS.

## Incident notifications

Notifications are sent only when an incident opens or resolves; repeated failed checks during an existing incident do not generate duplicate alerts. Configure destinations through environment variables. Destination URLs and SMTP credentials are never written to the database.

### HTTPS webhooks

Set one or more comma-separated HTTPS endpoints:

```bash
export STACKSENTRY_WEBHOOK_URLS="https://example.net/stack-sentry-hook"
```

Webhook requests contain an event name, incident ID, monitor details, timestamp, reason and failure count. Redirects are not followed.

### Discord

Create a Discord incoming webhook and configure its URL:

```bash
export STACKSENTRY_DISCORD_WEBHOOK_URLS="https://discord.com/api/webhooks/ID/TOKEN"
```

Multiple Discord webhook URLs can be comma-separated.

### SMTP email

Configure an SMTP server and recipients:

```bash
export STACKSENTRY_SMTP_HOST="smtp.example.net"
export STACKSENTRY_SMTP_PORT="587"
export STACKSENTRY_SMTP_USERNAME="alerts@example.net"
export STACKSENTRY_SMTP_PASSWORD="your-smtp-password"
export STACKSENTRY_SMTP_STARTTLS="true"
export STACKSENTRY_EMAIL_FROM="alerts@example.net"
export STACKSENTRY_EMAIL_TO="you@example.net"
```

Use `STACKSENTRY_SMTP_SSL=true` for implicit TLS (typically port 465). SMTP authentication is optional when the server permits relay without credentials. Keep all credentials in the process environment or your deployment's secret manager.

Each destination receives up to three attempts. Delivery failures are logged and do not interrupt monitor checks. The final outcome is stored in SQLite and can be inspected through `GET /api/v1/notifications/deliveries`.

## Tuning a monitor

```bash
stacksentry add api-health https://example.com/health \
  --interval 30 \
  --timeout 8 \
  --expected-status 200,204 \
  --keyword healthy \
  --failure-threshold 3 \
  --recovery-threshold 2 \
  --retries 2 \
  --retry-delay 1.5
```

- `--failure-threshold`: consecutive failed checks required to open an incident.
- `--recovery-threshold`: consecutive successful checks required to resolve an open incident.
- `--retries`: additional attempts for transient failures.
- `--retry-delay`: seconds between attempts.

Defaults preserve earlier behavior: one failure opens an incident, one success resolves it, and no retries are made. Retries are limited to timeouts, connection/DNS errors, HTTP client errors and status codes 408, 425, 429, 500, 502, 503 and 504.

## Pause and resume

```bash
stacksentry disable 1
stacksentry enable 1
stacksentry list
```

Pausing a monitor keeps its configuration and history. The scheduler only checks enabled monitors. A manual `stacksentry check` still runs a one-off check for a paused monitor.

## Scheduler concurrency

The scheduler runs at most 10 checks at once by default. Set `STACKSENTRY_MAX_CONCURRENT_CHECKS` to a value from 1 to 100 to change the limit.

```bash
STACKSENTRY_MAX_CONCURRENT_CHECKS=20 stacksentry run
```

## Security notes

StackSentry is intended for a trusted, self-hosted operator in this release. It rejects non-HTTP(S) schemes, URL credentials, localhost, literal private/special-use IP addresses, and hostnames that resolve to non-public addresses. Redirect targets are validated before they are followed, and response bodies are capped at 1 MB for keyword checks.

**This is not yet a hardened multi-tenant monitoring service.** HTTP checks use a connection-time DNS resolver and connect to the exact validated IP while retaining the original hostname for TLS verification. Redirect destinations are validated before they are followed. These protections reduce SSRF and DNS-rebinding risk, but do not replace deployment-level outbound network restrictions or multi-tenant isolation. The API uses one operator-managed shared key, not per-user identities or scoped credentials. Run StackSentry with restricted network permissions and place it behind HTTPS before remote access.

## Development

```bash
python -m pip install -e ".[dev]"
ruff check .
pytest -q
```

GitHub Actions runs lint and tests on Python 3.11, 3.12 and 3.13.

## Roadmap

- [x] HTTP/HTTPS checks, SQLite storage and CLI
- [x] Incident lifecycle, uptime calculation and scheduler controls
- [x] Failure/recovery thresholds, transient retries and diagnostics
- [x] Authenticated REST API for monitor and incident operations
- [x] Web dashboard
- [x] Discord, email and webhook incident notifications
- [x] DNS, TCP, TLS expiry and heartbeat monitors
- [x] Public status pages
- [x] Docker deployment with a bundled dashboard and persistent SQLite volume
- [ ] PostgreSQL support
- [ ] Per-user authentication, scoped API keys, rate limiting and hardened multi-tenant operation

## License

MIT. See [LICENSE](LICENSE).
