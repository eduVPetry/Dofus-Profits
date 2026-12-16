"""The clipboard, shared by the window and the automation.

The market search is filled by pasting the item name into the game. Under a
Wayland session the game runs on XWayland and pastes from the X clipboard, but
pyperclip picks the Wayland clipboard (wl-copy), which X does not see: measured on
Fedora with KDE, no program held the X clipboard after a copy, and the game
pasted nothing. So under Wayland the X clipboard is used, through xclip.

xclip is run from here, under X too, since pyperclip waits for it without limit: reading the clipboard
asks the program that holds it, which may never answer (a frozen one).
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys

import pyperclip

from ..models.i18n import N_, _
from .display_server import wayland_session

XCLIP_MISSING = N_(
    "clipboard: on Wayland the game (XWayland) pastes text only from the X clipboard. Install "
    "xclip (Fedora: sudo dnf install xclip)"
)

XCLIP = ("xclip", "-selection", "clipboard")
XCLIP_SECONDS = 3  # it answers within milliseconds


def x_clipboard_needed() -> bool:
    """Wayland session with an X server: the game pastes from X, so copies must go there."""
    return wayland_session() and bool(os.environ.get("DISPLAY"))


def problem() -> str | None:
    """Why copying for the game cannot work here, or None."""
    if x_clipboard_needed() and shutil.which("xclip") is None:
        return _(XCLIP_MISSING)
    return None


def _uses_xclip() -> bool:
    """Whether the clipboard is X's, with xclip installed to reach it."""
    linux = sys.platform.startswith("linux")
    return linux and bool(os.environ.get("DISPLAY")) and shutil.which("xclip") is not None


def _xclip(*arguments: str, text: str | None = None) -> str:
    """Run xclip, sending it ``text`` (a copy) or returning what it prints (a paste).

    Raises PyperclipException when it does not answer in time, or when a copy fails."""
    copying = text is not None
    try:
        done = subprocess.run(
            [*XCLIP, *arguments],
            input=text.encode() if text is not None else None,
            # Not captured when copying: xclip stays in the background, serving the text, with its output open
            stdout=subprocess.DEVNULL if copying else subprocess.PIPE,
            stderr=subprocess.DEVNULL,  # it complains when the clipboard is empty
            timeout=XCLIP_SECONDS,
        )
    except subprocess.TimeoutExpired:
        raise pyperclip.PyperclipException(_("xclip did not answer in time")) from None
    # Only for a copy: the clipboard would keep its earlier text, and that would be searched in the market.
    # A paste also fails when the clipboard is empty, which is no error.
    if copying and done.returncode != 0:
        raise pyperclip.PyperclipException(_("xclip could not copy the text"))
    return (done.stdout or b"").decode()


def copy(text: str) -> None:
    """Put ``text`` on the clipboard the game pastes from."""
    if _uses_xclip():
        _xclip(text=text)
    else:
        pyperclip.copy(text)


def paste() -> str:
    """The clipboard's text."""
    return _xclip("-o") if _uses_xclip() else str(pyperclip.paste())
