"""Platform adapter for app/services/automation.py: which window has the focus, on each system.

Each capability is detected at run time; nothing here claims to work where it
was not verified. Status (see docs/IMPLEMENTATION_PLAN.md §1):

* Windows: focused window and its process via pygetwindow and the Win32 API.
  Tested with the game (Windows 11).
* Linux X11 session: focused window via python-xlib (EWMH ``_NET_ACTIVE_WINDOW``).
  Not yet tested with the game.
* Linux Wayland session: X cannot be trusted there. Measured on Fedora with KDE
  under Wayland: while a native Wayland window such as the terminal has the
  focus, X kept reporting the last X window (the game) as active, input-focused
  and ``_NET_WM_STATE_FOCUSED``. On KDE the focused window and its process are
  asked of KDE's window manager instead (``app/services/kwin_focus.py``, over D-Bus with
  jeepney). On other Wayland desktops, and on macOS, the focused window is
  reported as unknown, so the session asks the user to confirm before any input.

This module needs a desktop session, so it is excluded from coverage; the
safety logic itself is in app/services/automation.py and is fully tested.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Callable
from typing import TYPE_CHECKING

from pytesseract import get_tesseract_version

from ..models.i18n import _
from . import auto, clipboard, kwin_focus, uinput_input
from .automation import Window
from .display_server import wayland_session

if TYPE_CHECKING:  # loaded at run time, on the platform that has them
    from jeepney.io.blocking import DBusConnection
    from Xlib.display import Display
    from Xlib.xobject.drawable import Window as XWindow

KWIN_SERVICE = "org.kde.KWin"
DBUS_CALL_SECONDS = 2.0


class DesktopBackend:
    """The real desktop: input, focus, clipboard and the abort key, each checked at run time."""

    def __init__(self) -> None:
        self._x_display: Display | None = None
        self._kwin: kwin_focus.FocusTracker | None = None
        self._kwin_tried = False  # once per session: a desktop without KWin is not asked again

    # ---- capability probe
    def problems(self) -> list[str]:
        """Why automated input cannot run here, in the interface's language; empty when it can."""
        problems: list[str] = []
        if sys.platform.startswith("linux") and not os.environ.get("DISPLAY"):
            problems.append(
                _(
                    "nenhum servidor X disponível (DISPLAY não definido). Em Wayland a automação só funciona "
                    "com XWayland; em Wayland puro informe os preços manualmente"
                )
            )
        else:
            try:
                gui = auto._get_gui()
                gui.screenshot(bbox=(0, 0, 1, 1))
            except Exception as exc:  # any backend failure means "unavailable", never a crash
                problems.append(
                    _("mouse, teclado ou captura de tela indisponíveis ({kind}: {error})").format(
                        kind=exc.__class__.__name__, error=exc
                    )
                )
        try:
            get_tesseract_version()
        except Exception:
            problems.append(_("Tesseract OCR não encontrado (instale-o e verifique se está no PATH)"))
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
                _(
                    "área de transferência indisponível ({kind}). No Linux é necessário xclip, xsel ou wl-clipboard"
                ).format(kind=exc.__class__.__name__)
            )
        return problems

    # ---- focus
    def active_window(self) -> Window | None:
        """The focused window, or None when this system cannot tell."""
        if sys.platform == "win32":
            return self._windows_active_window()
        elif sys.platform.startswith("linux") and os.environ.get("DISPLAY") and not wayland_session():
            return self._x11_active_window()
        elif wayland_session():  # X reports a stale window there (see above): ask KDE's window manager
            return self._kwin_active_window()
        else:  # macOS
            return None

    def _kwin_active_window(self) -> Window | None:
        """The focused window according to KWin; the tracker is started on first use."""
        if not self._kwin_tried:
            self._kwin_tried = True
            self._kwin = kwin_focus.FocusTracker.start(_JeepneyBus)
        return self._kwin.window() if self._kwin is not None else None

    def close(self) -> None:
        """Stop the KWin tracker, if one was started."""
        if self._kwin is not None:
            self._kwin.stop()
        self._kwin = None
        self._kwin_tried = False

    def _windows_active_window(self) -> Window | None:
        """The focused window and its process, from the Win32 API."""
        try:
            from pygetwindow import getActiveWindow

            window = getActiveWindow()
        except Exception:
            return None
        if window is None:
            return Window(handle=0, title="")
        handle: int | None = getattr(window, "_hWnd", None)
        process = _windows_process_name(handle) if handle is not None else ""
        return Window(
            handle=handle if handle is not None else id(window), title=str(window.title or ""), process=process
        )

    def _x11_active_window(self) -> Window | None:
        """The focused window from X (``_NET_ACTIVE_WINDOW``); its process is not known."""
        try:
            from Xlib import X as xlib_x
            from Xlib import display as xlib_display

            if self._x_display is None:
                self._x_display = xlib_display.Display()
            display = self._x_display
            root: XWindow = display.screen().root  # the screen's fields are untyped in Xlib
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
        """Where the cursor is, in screen pixels, or None when this system cannot tell."""
        if wayland_session():
            # X's position is stale there, and the virtual mouse only knows where it moved the
            # cursor: only KWin can tell where the user put it (unknown elsewhere)
            self._kwin_active_window()  # starts the tracker, once per session
            if self._kwin is None:
                return None
            gui = auto._get_gui()
            return self._kwin.pointer(gui.screen_width, gui.screen_height)
        try:
            x, y = auto._get_gui().mouse.position
            return int(x), int(y)
        except Exception:
            return None

    def listen_for_abort_key(self, on_press: Callable[[], None]) -> Callable[[], None] | None:
        """Call ``on_press`` when the abort key is pressed; returns how to stop
        listening, or None when keys cannot be watched here.
        """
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
        """The clipboard's text, or None when it cannot be read."""
        try:
            return clipboard.paste()
        except Exception:
            return None

    def write_clipboard(self, text: str) -> None:
        """Put ``text`` on the clipboard; a failure is ignored (restoring it is best effort)."""
        try:
            clipboard.copy(text)
        except Exception:
            pass  # restoring the clipboard is best effort


class _JeepneyBus:
    """A D-Bus session connection for app/services/kwin_focus.py, with jeepney (Linux only, loaded at run time)."""

    def __init__(self) -> None:
        from jeepney.io.blocking import open_dbus_connection

        self._connection: DBusConnection = open_dbus_connection(bus="SESSION")

    @property
    def name(self) -> str:
        """This connection's unique name on the bus."""
        return str(self._connection.unique_name)

    def call(
        self, path: str, interface: str, method: str, signature: str = "", body: tuple[object, ...] = ()
    ) -> tuple[object, ...]:
        """Call a method of KWin's and return its reply's body."""
        from jeepney import DBusAddress, new_method_call
        from jeepney.wrappers import unwrap_msg  # not exported by jeepney itself

        address = DBusAddress(path, bus_name=KWIN_SERVICE, interface=interface)
        message = new_method_call(address, method, signature or None, body)
        reply = self._connection.send_and_get_reply(message, timeout=DBUS_CALL_SECONDS)
        return tuple(unwrap_msg(reply))  # raises DBusErrorResponse on an error reply

    def next_call(self, timeout: float) -> tuple[str, str, tuple[object, ...]] | None:
        """The next method call sent to this program, answered at once: ``(interface, method, body)``,
        or None when none came within ``timeout`` seconds.
        """
        from jeepney import HeaderFields, MessageFlag, MessageType, new_method_return

        try:
            message = self._connection.receive(timeout=timeout)
        except TimeoutError:
            return None
        header = message.header
        if header.message_type != MessageType.method_call:
            return None  # e.g. the bus's own signals
        if not header.flags & MessageFlag.no_reply_expected:
            self._connection.send(new_method_return(message))
        fields = header.fields
        interface = fields.get(HeaderFields.interface, "")
        method = fields.get(HeaderFields.member, "")
        return str(interface), str(method), tuple(message.body)

    def close(self) -> None:
        """Close the connection."""
        self._connection.close()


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
