"""Single source of the current time, so tests can freeze it (test seam)."""

from datetime import datetime


def now() -> datetime:
    return datetime.now()
