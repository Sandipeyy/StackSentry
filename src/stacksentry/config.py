"""Runtime configuration helpers."""

from __future__ import annotations

import os
from pathlib import Path


def database_path() -> Path:
    configured = os.environ.get("STACKSENTRY_DB")
    if configured:
        return Path(configured).expanduser()
    return Path.home() / ".local" / "share" / "stacksentry" / "stacksentry.db"
