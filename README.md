# StackSentry

**Open-source website and API monitoring for developers.**

StackSentry is a self-hosted monitoring engine for public HTTP and HTTPS endpoints. It records response history, measures uptime, and tracks incidents without turning every short-lived network hiccup into an outage.

> Current release: `0.3.0` — monitoring thresholds, retries and diagnostics. The REST API, dashboard and notification integrations are planned work, not included features.

## What works today

- HTTP and HTTPS GET checks
- Configurable intervals, timeouts and accepted status codes
- Optional response keyword assertions
- Per-monitor failure and recovery thresholds
- Bounded retries for transient network failures and selected HTTP responses
- Failure classification for timeouts, DNS, connection, HTTP status and keyword checks
- SQLite persistence for monitors, check history and incidents
- Uptime calculation from recorded checks
- Enable and pause controls that preserve history
- Bounded scheduler concurrency
- CLI commands for monitor management, immediate checks, history and continuous monitoring
- Initial SSRF protections, redirect validation and response-body limits

## Requirements

- Python 3.11 or newer
- Network access to the public endpoints you intend to monitor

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

## Tuning a monitor

Thresholds and retry settings are configured when a monitor is created:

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
- `--retries`: additional attempts for transient failures. The final attempt is the result recorded in history.
- `--retry-delay`: seconds between attempts.

Defaults preserve the earlier behavior: one failure opens an incident, one success resolves it, and no retries are made. Retries are limited to timeouts, connection/DNS errors, HTTP client errors and status codes 408, 425, 429, 500, 502, 503 and 504. Permanent HTTP responses such as 404 are not retried.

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

**This is not yet a hardened multi-tenant monitoring service.** DNS is validated before the HTTP client makes its connection, but the resolved address is not pinned to the socket. DNS rebinding and deployment-level egress controls need additional hardening before accepting monitor URLs from untrusted users. Run StackSentry with restricted network permissions and do not expose this preview as a public monitoring API.

## Development

```bash
python -m pip install -e ".[dev]"
ruff check .
pytest -q
```

GitHub Actions runs lint and tests on Python 3.11, 3.12 and 3.13.

## Roadmap

- [x] HTTP/HTTPS checks, SQLite storage and CLI
- [x] Basic incident lifecycle and uptime calculation
- [x] Monitor enable/pause controls and bounded concurrency
- [x] Failure/recovery thresholds, transient retries and diagnostics
- [ ] REST API and authentication
- [ ] Web dashboard
- [ ] Discord, Telegram, email and webhook notifications
- [ ] DNS, TCP, TLS expiry and heartbeat monitors
- [ ] Public status pages
- [ ] Docker deployment and PostgreSQL support
- [ ] Hardened multi-tenant and distributed monitoring

## License

MIT. See [LICENSE](LICENSE).
