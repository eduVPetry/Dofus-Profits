"""The clipboard, shared by the terminal and the automation.

The market search is filled by pasting the item name into the game. Under a
Wayland session the game runs on XWayland and pastes from the X clipboard, but
pyperclip picks the Wayland clipboard (wl-copy), which X does not see: measured on
Fedora with KDE, no program held the X clipboard after a copy, and the game
pasted nothing. So under Wayland the X clipboard is used, through xclip.
"""

from __future__ import annotations

import os
import shutil

import pyperclip

from ..models.i18n import N_, _
from .display_server import wayland_session

XCLIP_MISSING = N_(
    "área de transferência: em Wayland o jogo (XWayland) só cola texto da área de transferência do X. "
    "Instale o xclip (Fedora: sudo dnf install xclip)"
)

_configured = False


def x_clipboard_needed() -> bool:
    """Wayland session with an X server: the game pastes from X, so copies must go there."""
    return wayland_session() and bool(os.environ.get("DISPLAY"))


def problem() -> str | None:
    """Why copying for the game cannot work here, or None."""
    if x_clipboard_needed() and shutil.which("xclip") is None:
        return _(XCLIP_MISSING)
    return None


def _configure() -> None:
    """Choose the clipboard once: X's through xclip under Wayland, else pyperclip's default."""
    global _configured
    if not _configured:
        if x_clipboard_needed() and shutil.which("xclip") is not None:
            pyperclip.set_clipboard("xclip")
        _configured = True


def copy(text: str) -> None:
    """Put ``text`` on the clipboard the game pastes from."""
    _configure()
    pyperclip.copy(text)  # looked up at call time: set_clipboard replaces it


def paste() -> str:
    """The clipboard's text."""
    _configure()
    return str(pyperclip.paste())
