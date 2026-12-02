# Changelog

## 1.0.0

The first stable release for trusted, self-hosted deployments.

- Added `stacksentry config-check` to validate API credentials, database access, scheduler limits and optional notification settings.
- Aligned the Python package, dashboard and displayed application versions at 1.0.0.
- Updated the package metadata to Production/Stable and clarified the supported security model.
- Added a tagged GitHub release workflow that builds and attaches Python distribution archives.


## 0.9.0

- Added a multi-stage production Docker image that builds and serves the web dashboard with the API.
- Added Docker Compose deployment with persistent SQLite storage and environment-based configuration.
- Added an unauthenticated health endpoint for container health checks.
- Added non-root container execution and Docker build/configuration validation in CI.


## 0.7.0

- Added DNS resolution monitors with optional expected-IP checks.
- Added TCP port reachability and verified TLS certificate checks.
- Added push heartbeat monitors with configurable expiry windows.
- Extended monitor configuration across SQLite, CLI, REST API and dashboard.
- Added a backward-compatible SQLite migration for monitor types and heartbeat state.


## 0.6.0

- Added incident-opened and incident-resolved notifications for HTTPS webhooks, Discord and SMTP email.
- Added bounded delivery retries and persistent delivery history.
- Kept webhook destinations and SMTP credentials in environment configuration rather than SQLite.
- Added an authenticated API endpoint for recent notification delivery history.


## 0.5.0

- Added a React and TypeScript dashboard for monitor and incident overview.
- Added API-key connection flow; credentials remain in tab memory.
- Added monitor creation, immediate checks and deletion from the dashboard.
- Added responsive layouts for desktop and mobile screens.
- Added a dashboard build to GitHub Actions.

## 0.4.0

- Added an authenticated FastAPI REST API.
- Added monitor creation, listing, detail, deletion and manual check endpoints.
- Added recent check history and open incident endpoints.
- Added the `stacksentry serve` command.

## 0.3.0

- Added per-monitor consecutive failure and recovery thresholds.
- Added bounded retries for transient network failures and selected HTTP status codes.
- Classified check failures for clearer CLI history and diagnostics.
- Added automatic SQLite schema upgrades for existing databases.
- Preserved the previous defaults for existing monitoring behavior.

## 0.2.0

- Added monitor enable and pause controls.
- Bounded scheduler concurrency with a configurable limit.
- Added service tests and updated usage documentation.

## 0.1.0

- Initial HTTP/HTTPS monitoring engine, SQLite storage and CLI.
