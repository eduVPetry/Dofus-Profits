"""The lock that says the window is open: a second window does not open, nor is the data restored, meanwhile."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QDir, QLockFile

from ..services.desktop_entry import APP_ID


def window_lock_path() -> Path:
    """The lock's file, in the system's temporary folder."""
    return Path(QDir.tempPath()) / f"{APP_ID}.lock"


def lock_single_window(path: Path) -> QLockFile | None:
    """Take the lock that keeps a second window from opening, or None when an open window holds it.

    The file holds this process's id, so one left behind by a crash is taken over: its process is gone.
    Two windows would each save the prices and the settings over the other's.
    """
    lock = QLockFile(str(path))
    return lock if lock.tryLock(0) else None
