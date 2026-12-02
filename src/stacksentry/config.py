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
