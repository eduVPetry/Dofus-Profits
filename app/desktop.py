"""Platform adapter for app/automation.py (Q-08).

Each capability is detected at run time; nothing here claims to work where it
was not verified. Status (see docs/IMPLEMENTATION_PLAN.md §1):

* Windows: focused window via pygetwindow. Not yet tested on a real machine.
* Linux X11 session: focused window via python-xlib (EWMH ``_NET_ACTIVE_WINDOW``).
  Not yet tested with the game.
* Linux Wayland session (even with the game on XWayland), macOS: the focused
  window is reported as unknown, so the session asks the user to confirm before
  any input. Measured on KDE Wayland (owner's Fedora): while a native Wayland
  window such as the terminal has the focus, X keeps reporting the last X window
  (the game) as active, input-focused and ``_NET_WM_STATE_FOCUSED``, so X cannot
  tell the terminal from the game.

This module needs a desktop session, so it is excluded from coverage; the
safety logic itself is in app/automation.py and is fully tested.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Callable
from importlib import import_module
from typing import Any

from pytesseract import get_tesseract_version

from . import auto, clipboard, uinput_input
from .automation import Window
from .display_server import wayland_session


class DesktopBackend:
    def __init__(self) -> None:
        self._x_display: Any = None

    # ---- capability probe
    def problems(self) -> list[str]:
        problems: list[str] = []
        if sys.platform.startswith("linux") and not os.environ.get("DISPLAY"):
            problems.append(
                "nenhum servidor X disponível (DISPLAY não definido). Em Wayland a automação só funciona "
                "com XWayland; em Wayland puro informe os preços manualmente"
            )
        else:
            try:
                gui = auto._get_gui()
                gui.screenshot(bbox=(0, 0, 1, 1))
            except Exception as exc:  # any backend failure means "unavailable", never a crash
                problems.append(f"mouse, teclado ou captura de tela indisponíveis ({exc.__class__.__name__}: {exc})")
        try:
            get_tesseract_version()
        except Exception:
            problems.append("Tesseract OCR não encontrado (instale-o e verifique se está no PATH)")
        if wayland_session():
            uinput_problem = uinput_input.problem()
            if uinput_problem is not None:
                problems.append(uinput_problem)
        clipboard_problem = clipboard.problem()
        if clipboard_problem is not None:
            problems.append(clipboard_problem)
        try:
            clipboard.paste()
        except Exception as exc:
            problems.append(
                f"área de transferência indisponível ({exc.__class__.__name__}). "
                "No Linux é necessário xclip, xsel ou wl-clipboard"
            )
        return problems

    # ---- focus
    def active_window(self) -> Window | None:
        if sys.platform == "win32":
            return self._windows_active_window()
        elif sys.platform.startswith("linux") and os.environ.get("DISPLAY") and not wayland_session():
            return self._x11_active_window()
        else:  # macOS, or Wayland, where X reports a stale window (see above)
            return None

    def _windows_active_window(self) -> Window | None:
        try:
            window = import_module("pygetwindow").getActiveWindow()
        except Exception:
            return None
        if window is None:
            return Window(handle=0, title="")
        handle = getattr(window, "_hWnd", None)
        process = _windows_process_name(handle) if handle is not None else ""
        return Window(
            handle=handle if handle is not None else id(window), title=str(window.title or ""), process=process
        )

    def _x11_active_window(self) -> Window | None:
        try:
            xlib_display = import_module("Xlib.display")
            xlib_x = import_module("Xlib.X")
            if self._x_display is None:
                self._x_display = xlib_display.Display()
            display = self._x_display
            root = display.screen().root
            prop = root.get_full_property(display.intern_atom("_NET_ACTIVE_WINDOW"), xlib_x.AnyPropertyType)
            if prop is None or not len(prop.value):
                return None  # the window manager does not publish the focused window
            handle = int(prop.value[0])
            if handle == 0:
                return Window(handle=0, title="")  # e.g. a native Wayland window (such as the terminal) has focus
            window = display.create_resource_object("window", handle)
            name = window.get_full_property(display.intern_atom("_NET_WM_NAME"), display.intern_atom("UTF8_STRING"))
            if name is None:
                name = window.get_full_property(display.intern_atom("WM_NAME"), xlib_x.AnyPropertyType)
            raw = name.value if name is not None else b""
            title = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw)
            return Window(handle=handle, title=title)
        except Exception:
            return None

    # ---- abort signals
    def pointer(self) -> tuple[int, int] | None:
        try:
            x, y = auto._get_gui().mouse.position
            return int(x), int(y)
        except Exception:
            return None

    def listen_for_abort_key(self, on_press: Callable[[], None]) -> Callable[[], None] | None:
        try:
            from pynput.keyboard import Key, Listener

            def handle(key: object) -> None:
                if key == Key.f8:
                    on_press()

            listener = Listener(on_press=handle)
            listener.start()
            return listener.stop
        except Exception:
            return None

    # ---- clipboard
    def read_clipboard(self) -> str | None:
        try:
            return clipboard.paste()
        except Exception:
            return None

    def write_clipboard(self, text: str) -> None:
        try:
            clipboard.copy(text)
        except Exception:
            pass  # restoring the clipboard is best effort


def _windows_process_name(hwnd: int) -> str:
    """Executable name without extension (e.g. "Dofus") of the window's process; "" when unknown."""
    # An if/else on sys.platform: mypy skips the other platform's branch (ctypes.WinDLL exists only on Windows).
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes

            user32 = ctypes.WinDLL("user32")
            kernel32 = ctypes.WinDLL("kernel32")
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(pid))
            process = kernel32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
            if not process:
                return ""
            try:
                size = wintypes.DWORD(32768)
                path = ctypes.create_unicode_buffer(size.value)
                if not kernel32.QueryFullProcessImageNameW(process, 0, path, ctypes.byref(size)):
                    return ""
            finally:
                kernel32.CloseHandle(process)
            return os.path.splitext(os.path.basename(path.value))[0]
        except Exception:
            return ""
    else:
        return ""
