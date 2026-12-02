"""Runtime configuration helpers."""

from __future__ import annotations

import os
from pathlib import Path

DEFAULT_MAX_CONCURRENT_CHECKS = 10
MAX_CONCURRENT_CHECKS_LIMIT = 100


def database_path() -> Path:
    configured = os.environ.get("STACKSENTRY_DB")
    if configured:
        return Path(configured).expanduser()
    return Path.home() / ".local" / "share" / "stacksentry" / "stacksentry.db"


def max_concurrent_checks() -> int:
    """Return the configured scheduler concurrency, bounded to a safe range."""
    raw_value = os.environ.get("STACKSENTRY_MAX_CONCURRENT_CHECKS")
    if raw_value is None:
        return DEFAULT_MAX_CONCURRENT_CHECKS

    try:
        value = int(raw_value)
    except ValueError as exc:
        raise ValueError("STACKSENTRY_MAX_CONCURRENT_CHECKS must be an integer") from exc

    if not 1 <= value <= MAX_CONCURRENT_CHECKS_LIMIT:
        raise ValueError(
            "STACKSENTRY_MAX_CONCURRENT_CHECKS must be between 1 and "
            f"{MAX_CONCURRENT_CHECKS_LIMIT}"
        )
    return value



def validate_configuration() -> list[str]:
    """Return actionable configuration errors without exposing secret values."""
    import os
    from urllib.parse import urlsplit

    errors: list[str] = []
    api_key = os.environ.get("STACKSENTRY_API_KEY", "")
    if len(api_key) < 32 or api_key.lower().startswith(("replace-", "change-me", "your-")):
        errors.append(
            "STACKSENTRY_API_KEY must be a private random value of at least 32 characters"
        )

    try:
        max_concurrent_checks()
    except ValueError as exc:
        errors.append(str(exc))

    database = database_path()
    try:
        database.parent.mkdir(parents=True, exist_ok=True)
        if database.exists() and not database.is_file():
            errors.append("STACKSENTRY_DB must point to a file path")
        elif database.exists() and not os.access(database, os.W_OK):
            errors.append("STACKSENTRY_DB is not writable")
        elif not os.access(database.parent, os.W_OK):
            errors.append("The STACKSENTRY_DB directory is not writable")
    except OSError:
        errors.append("The STACKSENTRY_DB directory cannot be created or accessed")

    for variable in ("STACKSENTRY_WEBHOOK_URLS", "STACKSENTRY_DISCORD_WEBHOOK_URLS"):
        for destination in os.environ.get(variable, "").split(","):
            destination = destination.strip()
            if not destination:
                continue
            try:
                parsed = urlsplit(destination)
                valid = parsed.scheme == "https" and bool(parsed.hostname)
            except ValueError:
                valid = False
            if not valid:
                errors.append(f"{variable} entries must be valid HTTPS URLs")
                break

    smtp_host = os.environ.get("STACKSENTRY_SMTP_HOST", "").strip()
    email_from = os.environ.get("STACKSENTRY_EMAIL_FROM", "").strip()
    email_to = os.environ.get("STACKSENTRY_EMAIL_TO", "").strip()
    smtp_values = (smtp_host, email_from, email_to)
    if any(smtp_values) and not all(smtp_values):
        errors.append(
            "SMTP notifications require STACKSENTRY_SMTP_HOST, "
            "STACKSENTRY_EMAIL_FROM and STACKSENTRY_EMAIL_TO"
        )

    if smtp_host:
        try:
            smtp_port = int(os.environ.get("STACKSENTRY_SMTP_PORT", "587"))
            if not 1 <= smtp_port <= 65535:
                raise ValueError
        except ValueError:
            errors.append("STACKSENTRY_SMTP_PORT must be an integer from 1 to 65535")

        username = os.environ.get("STACKSENTRY_SMTP_USERNAME", "")
        password = os.environ.get("STACKSENTRY_SMTP_PASSWORD", "")
        if bool(username) != bool(password):
            errors.append(
                "STACKSENTRY_SMTP_USERNAME and STACKSENTRY_SMTP_PASSWORD must be set together"
            )

        use_ssl = os.environ.get("STACKSENTRY_SMTP_SSL", "").lower() in {"1", "true", "yes"}
        use_starttls = os.environ.get("STACKSENTRY_SMTP_STARTTLS", "true").lower() not in {
            "0", "false", "no",
        }
        if use_ssl and use_starttls:
            errors.append("Use either STACKSENTRY_SMTP_SSL or STARTTLS, not both")

    return errors
