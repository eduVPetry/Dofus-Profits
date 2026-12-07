"""Which display server the program runs under (Linux)."""

from __future__ import annotations

import os
import sys


def wayland_session() -> bool:
    """A Wayland session. The game then runs on XWayland, and several X facilities do not reach
    the compositor: the focused window, the clipboard and pointer input (see app/desktop.py,
    app/clipboard.py and app/uinput_input.py)."""
    if not sys.platform.startswith("linux"):
        return False
    return bool(os.environ.get("WAYLAND_DISPLAY")) or os.environ.get("XDG_SESSION_TYPE") == "wayland"
