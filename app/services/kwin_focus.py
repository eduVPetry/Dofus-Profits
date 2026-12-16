"""The focused window on a KDE Plasma Wayland session, asked of KDE's window manager (KWin).

Under Wayland, X keeps reporting the game as active while a native Wayland window such as the
terminal has the focus (``app/services/desktop.py``), so X cannot tell whether the game has it.
KWin decides the focus, so it is asked instead.
For one automation run, a small KWin script sends every focus change to this program over
D-Bus, and ``FocusTracker.window()`` returns the latest one, with the window's process name:
the game is then recognised by its process, as on Windows (``Dofus.x64`` on Linux).

Measured with the game on Fedora (Plasma 6.8.4): every switch between the game, the terminal
and a browser was reported.

**The cursor too.** X knows the cursor only while it is over an XWayland window (the game), so
under Wayland it reports a stale position: the virtual mouse started its moves there, and the
cursor jumped to it, to the middle of the screen. The same script reports where KWin's cursor
is, at every move, and ``pointer`` converts it to screen pixels: KWin counts in logical units,
smaller than pixels when the display is scaled (2048 × 1152 for a 2560 × 1440 screen at 125 %). Measured: about 180 reports a second while the mouse moves, none at rest.

**Fail-safe:** when the reports stop (the connection was lost, or the tracker was stopped), the
focus becomes "no window", so the next checkpoint stops the automation instead of trusting an
old report. When KWin cannot be asked at all (another desktop, no D-Bus), ``start`` returns
None and ``app/services/desktop.py`` decides: on GNOME X is used, once it has shown that it can tell
the focus; anywhere else under Wayland the automation is refused and nothing is sent.

The D-Bus connection itself is ``Bus``; ``app/services/desktop.py`` provides it with jeepney.
"""

from __future__ import annotations

import json
import math
import shutil
import tempfile
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path
from threading import Event, Thread
from typing import Protocol

from .automation import Window

SCRIPTING_PATH = "/Scripting"
SCRIPTING_INTERFACE = "org.kde.kwin.Scripting"
SCRIPT_INTERFACE = "org.kde.kwin.Script"
INTERFACE = "org.dofusprofits.Focus"  # what the KWin script calls on this program
FIRST_REPORT_SECONDS = 1.0  # KWin reports the focused window as soon as the script runs
# The script's name in KWin: always the same, so a script left by a crash is found and unloaded by the next
# run. Only one window runs at a time (``app/views/window_lock.py``), so it is never another run's script
PLUGIN = "dofusprofits_focus"
POLL_SECONDS = 0.2  # how often the receiving thread checks whether it should stop
NO_WINDOW = Window(handle=0, title="")


class Bus(Protocol):
    """One D-Bus session connection (``app/services/desktop.py`` adapts jeepney's)."""

    @property
    def name(self) -> str:
        """This connection's unique name: where the KWin script sends its reports."""
        ...

    def call(
        self, path: str, interface: str, method: str, signature: str = "", body: tuple[object, ...] = ()
    ) -> tuple[object, ...]:
        """Call a KWin method and return the values of its reply. Raises on an error reply."""
        ...

    def next_call(self, timeout: float) -> tuple[str, str, tuple[object, ...]] | None:
        """The next method call made to this connection, as (interface, method, values), already
        answered; None when none came within ``timeout`` seconds (or another kind of message came)."""
        ...

    def close(self) -> None:
        """Close the connection."""
        ...


def kwin_script(destination: str) -> str:
    """The KWin script (Plasma 6 API): report the focused window, and the cursor with the size of
    the screen it is measured in, now and at every change. The values go as strings, so their
    D-Bus types always match."""
    return f"""function report(w) {{
    callDBus({json.dumps(destination)}, "/", "{INTERFACE}", "focus",
             w ? String(w.internalId) : "", w ? String(w.pid) : "", w ? String(w.caption) : "");
}}
function pointer() {{
    var p = workspace.cursorPos, s = workspace.virtualScreenSize;
    callDBus({json.dumps(destination)}, "/", "{INTERFACE}", "pointer",
             String(p.x), String(p.y), String(s.width), String(s.height));
}}
report(workspace.activeWindow);
workspace.windowActivated.connect(report);
pointer();
workspace.cursorPosChanged.connect(pointer);
"""


def process_name(pid: str, proc: Path = Path("/proc")) -> str:
    """The name of process ``pid`` (as ``/proc/<pid>/comm`` gives it), or "" when unknown."""
    if not pid.isdigit():
        return ""
    try:
        return (proc / pid / "comm").read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def cursor(width: int, height: int) -> tuple[int, int] | None:
    """Where the cursor is, in pixels of a ``width`` × ``height`` screen, as the running tracker
    reports it; None when no tracker runs (no automation session, or not KDE)."""
    tracker = FocusTracker.running
    return tracker.pointer(width, height) if tracker is not None else None


def _number(text: object) -> float | None:
    """A number KWin sent as text, or None when it is not one."""
    if not isinstance(text, str):
        return None
    try:
        value = float(text)
    except ValueError:
        return None
    return value if math.isfinite(value) else None


class FocusTracker:
    """KWin's reports of the focused window and the cursor, for one automation run. Use ``start``
    and ``stop``."""

    running: FocusTracker | None = None  # the tracker of the current automation run, for ``cursor``

    def __init__(self, connect: Callable[[], Bus], *, proc: Path = Path("/proc")) -> None:
        self._connect = connect
        self._proc = proc
        self._control: Bus | None = None  # calls KWin (this thread)
        self._reports: Bus | None = None  # receives the reports (the receiving thread)
        self._folder: Path | None = None
        self._thread: Thread | None = None
        self._stopping = Event()
        self._first = Event()
        self._window = NO_WINDOW
        self._pointer: tuple[float, float, float, float] | None = None  # x, y, screen width and height

    @classmethod
    def start(
        cls, connect: Callable[[], Bus], *, proc: Path = Path("/proc"), wait: float = FIRST_REPORT_SECONDS
    ) -> FocusTracker | None:
        """Load the KWin script and wait for its first report. None when KWin cannot be asked
        (another desktop, no D-Bus session, the script refused or silent): nothing is left loaded."""
        tracker = cls(connect, proc=proc)
        try:
            tracker._load()
        except Exception:  # any failure means "focus unknown", never a crash (as in app/services/desktop.py)
            tracker.stop()
            return None
        if not tracker._first.wait(wait):
            tracker.stop()
            return None
        cls.running = tracker
        return tracker

    def window(self) -> Window:
        """The focused window KWin reported last; ``NO_WINDOW`` once the reports have stopped."""
        return self._window

    def pointer(self, width: int, height: int) -> tuple[int, int] | None:
        """Where KWin reported the cursor last, in pixels of a ``width`` × ``height`` screen; None
        before the first report and once the reports have stopped."""
        if self._pointer is None:
            return None
        x, y, screen_width, screen_height = self._pointer
        return (
            min(width - 1, max(0, int(x * width / screen_width))),
            min(height - 1, max(0, int(y * height / screen_height))),
        )

    def stop(self) -> None:
        """Unload the KWin script and close the connections. Safe to call more than once."""
        self._stopping.set()
        if self._control is not None:
            with suppress(Exception):
                self._control.call(SCRIPTING_PATH, SCRIPTING_INTERFACE, "unloadScript", "s", (PLUGIN,))
        if self._thread is not None:
            self._thread.join(timeout=5 * POLL_SECONDS)
        for bus in (self._control, self._reports):
            if bus is not None:
                with suppress(Exception):
                    bus.close()
        if self._folder is not None:
            shutil.rmtree(self._folder, ignore_errors=True)
        self._control = self._reports = self._folder = self._thread = None
        self._window = NO_WINDOW
        self._pointer = None
        if FocusTracker.running is self:
            FocusTracker.running = None

    def _load(self) -> None:
        """Load the focus script into KWin, with a connection for calls and one for its reports."""
        self._control = control = self._connect()
        self._reports = reports = self._connect()
        self._folder = Path(tempfile.mkdtemp(prefix="dofus-profits-kwin-"))
        script = self._folder / "focus.js"
        script.write_text(kwin_script(reports.name), encoding="utf-8")
        # A script of this program left by an interrupted run would report to a closed connection
        control.call(SCRIPTING_PATH, SCRIPTING_INTERFACE, "unloadScript", "s", (PLUGIN,))
        (script_id,) = control.call(SCRIPTING_PATH, SCRIPTING_INTERFACE, "loadScript", "ss", (str(script), PLUGIN))
        if not isinstance(script_id, int) or script_id < 0:
            raise RuntimeError(f"KWin did not load the script ({script_id!r})")
        self._thread = Thread(target=self._receive, args=(reports,), name="kwin-focus", daemon=True)
        self._thread.start()  # before the script runs, so its first report is received
        control.call(f"{SCRIPTING_PATH}/Script{script_id}", SCRIPT_INTERFACE, "run")

    def _receive(self, reports: Bus) -> None:
        """Take KWin's reports until stopped; a lost connection ends them, and the focus becomes no window."""
        with suppress(Exception):  # the connection was lost: no later report can come
            while not self._stopping.is_set():
                call = reports.next_call(POLL_SECONDS)
                if call is not None:
                    self._report(*call)
        self._window = NO_WINDOW  # stopped or lost: an old report must not be trusted
        self._pointer = None

    def _report(self, interface: str, method: str, values: tuple[object, ...]) -> None:
        """Keep one report from the script: the focused window, or where the cursor is."""
        if interface == INTERFACE and method == "pointer" and len(values) == 4:
            x, y, screen_width, screen_height = (_number(value) for value in values)
            if x is not None and y is not None and screen_width and screen_height:  # a size of 0 is no screen
                if screen_width > 0 and screen_height > 0:
                    self._pointer = (x, y, screen_width, screen_height)
            return
        if interface != INTERFACE or method != "focus" or len(values) != 3:
            return
        handle, pid, title = values
        if not (isinstance(handle, str) and isinstance(pid, str) and isinstance(title, str)):
            return
        self._window = Window(handle, title, process_name(pid, self._proc)) if handle else NO_WINDOW
        self._first.set()
