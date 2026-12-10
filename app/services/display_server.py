"""Which display server the program runs under (Linux)."""

from __future__ import annotations

import os
import sys


def wayland_session() -> bool:
    """A Wayland session. The game then runs on XWayland, and several X facilities do not reach
    the compositor: the focused window, the clipboard and pointer input (see app/services/desktop.py,
    app/services/clipboard.py and app/services/uinput_input.py)."""
    # if/else, not an early return: mypy then skips the other platform's branch instead of
    # reporting it as unreachable (it checks both platforms)
    if sys.platform.startswith("linux"):
        return bool(os.environ.get("WAYLAND_DISPLAY")) or os.environ.get("XDG_SESSION_TYPE") == "wayland"
    else:
        return False


def gnome_wayland_session() -> bool:
    """A Wayland session on GNOME, where X can tell the focused window (see app/services/desktop.py)."""
    desktops = os.environ.get("XDG_CURRENT_DESKTOP", "").casefold().split(":")  # e.g. "ubuntu:GNOME"
    return wayland_session() and "gnome" in desktops
