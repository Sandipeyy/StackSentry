# StackSentry

**Open-source website and API monitoring for developers.**

StackSentry Core is an early-stage, self-hosted monitoring engine. It checks public HTTP/HTTPS endpoints, records response history, tracks uptime, and opens or resolves incidents when a monitor changes state.

> Current release: `0.1.0` — core engine preview. The REST API, dashboard, notifications, and distributed probes are planned milestones, not included features.

## What works today

- HTTP and HTTPS GET checks
- Configurable check intervals and request timeouts
- Accepted HTTP status-code sets
- Optional response keyword assertions
- Response-time measurements
- SQLite persistence for monitors and check history
- Basic uptime calculation from recorded checks
- Failure and recovery incident lifecycle
- CLI commands for monitor management, immediate checks, history, and continuous monitoring
- Initial SSRF protections for local and non-public targets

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
stacksentry add homepage https://example.com --interval 60 --timeout 10
stacksentry list
stacksentry check 1
stacksentry history 1
stacksentry run
```

The minimum supported interval is 10 seconds. The default database location is:

```text
~/.local/share/stacksentry/stacksentry.db
```

Override it with `STACKSENTRY_DB`:

```bash
STACKSENTRY_DB=./stacksentry.db stacksentry init
```

### Accepted status codes and keyword checks

```bash
stacksentry add api-health https://example.com/health \
  --interval 30 \
  --expected-status 200,204 \
  --keyword healthy
```

### Remove a monitor

```bash
stacksentry remove 1
stacksentry remove 1 --yes
```

Removing a monitor also removes its check history and incidents.

## Security notes

StackSentry Core is intended for a trusted, self-hosted operator in this initial release. It rejects non-HTTP(S) schemes, URL credentials, localhost, literal private/special-use IP addresses, and hostnames that resolve to non-public addresses. Redirect targets are validated before they are followed, and response bodies are capped at 1 MB for keyword checks.

**This is not yet a hardened multi-tenant monitoring service.** DNS is validated before the HTTP client makes its connection, but the resolved address is not pinned to the socket. DNS rebinding and deployment-level egress controls require additional hardening before accepting monitor URLs from untrusted users. Run the service with restricted network permissions and do not expose this preview as a public monitoring API.

## Development

```bash
python -m pip install -e ".[dev]"
ruff check .
pytest -q
```

GitHub Actions runs lint and tests on Python 3.11, 3.12, and 3.13.

## Roadmap

- [x] Core HTTP/HTTPS check execution
- [x] SQLite monitor and result persistence
- [x] Basic incident open/recovery tracking
- [x] CLI and continuous scheduler
- [x] Initial automated tests and CI
- [ ] REST API and authentication
- [ ] Web dashboard
- [ ] Discord, Telegram, email, and webhook notifications
- [ ] DNS, TCP, TLS expiry, and heartbeat monitors
- [ ] Public status pages
- [ ] Docker deployment and PostgreSQL support
- [ ] Hardened multi-tenant and distributed monitoring

## License

MIT. See [LICENSE](LICENSE).
