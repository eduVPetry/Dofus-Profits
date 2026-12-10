"""Where a letter is on the user's keyboard layout, for the virtual keyboard (Wayland).

A uinput key is a physical position, which the compositor turns into a letter through the active
layout: the position of A on a QWERTY keyboard is Q on an AZERTY one, so Ctrl+A was received as Ctrl+Q.
The compositor gives XWayland its keymap, and the layout in use while an X window (the game) has the
focus, so X is asked through libX11 (python-xlib has no XKB, needed for several layouts).
"""

from __future__ import annotations

import ctypes
from collections.abc import Callable

X_KEYCODES = range(8, 256)
X_KEYCODE_OFFSET = 8  # X's keycode = Linux's key code + 8
XKB_USE_CORE_KBD = 0x0100


class _XkbState(ctypes.Structure):
    """libX11's ``XkbStateRec``: only ``group``, the layout in use, is read."""

    _fields_ = [
        ("group", ctypes.c_ubyte),
        ("locked_group", ctypes.c_ubyte),
        ("base_group", ctypes.c_ushort),
        ("latched_group", ctypes.c_ushort),
        ("modifiers", ctypes.c_ubyte * 9),
        ("pointer_buttons", ctypes.c_ushort),
    ]


def find_key(letter: str, keysym_at: Callable[[int], int]) -> int | None:
    """The Linux code of the key that types ``letter``, or None when no key does (e.g. in Cyrillic).
    ``keysym_at`` gives what an X keycode types without modifiers."""
    for keycode in X_KEYCODES:
        if keysym_at(keycode) == ord(letter):  # a Latin letter's keysym is its character code
            return keycode - X_KEYCODE_OFFSET
    return None


def key_code(letter: str) -> int | None:  # pragma: no cover - needs an X server
    """The Linux code of the key that types ``letter`` on the active layout, or None when unknown.

    A new connection each time: an open one keeps the keymap it read first, and the user may change it.
    """
    try:
        x11 = ctypes.CDLL("libX11.so.6")
    except OSError:
        return None
    x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
    x11.XOpenDisplay.restype = ctypes.c_void_p
    x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
    x11.XkbGetState.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.POINTER(_XkbState)]
    x11.XkbKeycodeToKeysym.argtypes = [ctypes.c_void_p, ctypes.c_ubyte, ctypes.c_int, ctypes.c_int]
    x11.XkbKeycodeToKeysym.restype = ctypes.c_ulong
    display = x11.XOpenDisplay(None)
    if not display:
        return None
    try:
        state = _XkbState()
        if x11.XkbGetState(display, XKB_USE_CORE_KBD, ctypes.byref(state)) != 0:
            return None
        return find_key(letter, lambda keycode: int(x11.XkbKeycodeToKeysym(display, keycode, state.group, 0)))
    finally:
        x11.XCloseDisplay(display)
