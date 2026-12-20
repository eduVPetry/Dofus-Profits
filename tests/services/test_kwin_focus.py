"""The focused window on KDE Wayland, from KDE's window manager: faked KWin and D-Bus.

The real connection (jeepney, ``app/services/desktop.py``) needs a desktop session; what the tracker does
with KWin's reports, and its fail-safe, are tested here on every platform.
"""

from __future__ import annotations

import os
import queue
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from app.services import kwin_focus
from app.services.automation import Window
from app.services.kwin_focus import NO_WINDOW, FocusTracker, kwin_script, process_name

GAME_REPORT = ("{game-uuid}", "100", "Dofus")
TERMINAL_REPORT = ("{konsole-uuid}", "200", "Dofus-Profits : bash — Konsole")
Report = tuple[str, str, str]


class FakeBus:
    """One connection to the fake KWin: calls are checked, reports wait in an inbox."""

    def __init__(self, kwin: FakeKWin, name: str) -> None:
        self.kwin = kwin
        self.name = name
        self.inbox: queue.Queue[tuple[str, str, tuple[object, ...]] | Exception] = queue.Queue()
        self.sent = 0  # messages put in the inbox
        self.handed = 0  # messages given to the tracker
        self.handled = 0  # messages the tracker has finished with
        self.closed = False

    def call(
        self, path: str, interface: str, method: str, signature: str = "", body: tuple[object, ...] = ()
    ) -> tuple[object, ...]:
        """Record a call to KWin and return its answer."""
        self.kwin.calls.append((path, interface, method, body))
        return self.kwin.answer(path, interface, method, signature, body)

    def next_call(self, timeout: float) -> tuple[str, str, tuple[object, ...]] | None:
        """The next report in the inbox, or None after ``timeout``."""
        self.handled = self.handed  # the tracker asks again only once it is done with the last one
        try:
            item = self.inbox.get(timeout=timeout)
        except queue.Empty:
            return None
        self.handed += 1
        if isinstance(item, Exception):
            raise item
        return item

    def deliver(self, item: tuple[str, str, tuple[object, ...]]) -> None:
        """Send a call to the tracker and wait until it has dealt with it."""
        self.inbox.put(item)
        self.sent += 1
        sent = self.sent
        _until(lambda: self.handled >= sent)

    def close(self) -> None:
        """Close the connection; it fails when KWin has gone away."""
        self.closed = True
        if self.kwin.gone:
            raise OSError("connection already closed")


class FakeKWin:
    """KWin's scripting over the session bus, as the tracker uses it. The paths, interfaces and
    signatures are KWin's own (as on Plasma 6.8.4): a call that differs fails."""

    def __init__(self, first: Report | None = GAME_REPORT, load_result: object = 3) -> None:
        self.first = first  # what the script reports when it runs; None: it never reports
        self.load_result = load_result
        self.buses: list[FakeBus] = []
        self.calls: list[tuple[str, str, str, tuple[object, ...]]] = []
        self.loaded: dict[str, str] = {}  # plugin -> the script's text
        self.gone = False  # KWin restarted, or the session bus went away: every call fails

    def connect(self) -> FakeBus:
        """Open a new connection to the fake KWin."""
        bus = FakeBus(self, f":1.{100 + len(self.buses)}")
        self.buses.append(bus)
        return bus

    def answer(
        self, path: str, interface: str, method: str, signature: str, body: tuple[object, ...]
    ) -> tuple[object, ...]:
        """Answer a call as KWin's scripting does, checking its path, interface and signature."""
        if self.gone:
            raise OSError("org.freedesktop.DBus.Error.NoReply")
        if method == "run":
            expected = (f"/Scripting/Script{self.load_result}", "org.kde.kwin.Script", "", ())
            assert (path, interface, signature, body) == expected
            if self.first is not None:
                self.report(*self.first)
            return ()
        assert (path, interface) == ("/Scripting", "org.kde.kwin.Scripting")
        if method == "unloadScript":
            assert signature == "s"
            (plugin,) = body
            return (self.loaded.pop(str(plugin), None) is not None,)
        assert (method, signature) == ("loadScript", "ss")
        if isinstance(self.load_result, Exception):
            raise self.load_result
        script, plugin = body
        self.loaded[str(plugin)] = Path(str(script)).read_text(encoding="utf-8")
        return (self.load_result,)

    def reports_bus(self) -> FakeBus:
        """The connection the loaded script sends its reports to: the one whose name it was given."""
        (script,) = self.loaded.values()
        (bus,) = [bus for bus in self.buses if f'"{bus.name}"' in script]
        return bus

    def report(self, *values: object, interface: str = kwin_focus.INTERFACE, method: str = "focus") -> None:
        """The script reports a focus change; returns once the tracker has dealt with it."""
        self.reports_bus().deliver((interface, method, values))


@pytest.fixture
def proc(tmp_path: Path) -> Path:
    """A fake /proc: process 100 is the game, 200 the terminal."""
    for pid, name in (("100", "Dofus.x64"), ("200", "konsole")):
        (tmp_path / pid).mkdir()
        (tmp_path / pid / "comm").write_text(f"{name}\n", encoding="utf-8")
    return tmp_path


@pytest.fixture
def started(proc: Path) -> Iterator[tuple[FocusTracker, FakeKWin]]:
    """A tracker started on the fake KWin, stopped after the test."""
    kwin = FakeKWin()
    tracker = FocusTracker.start(kwin.connect, proc=proc)
    assert tracker is not None
    yield tracker, kwin
    tracker.stop()


def _until(condition: Callable[[], bool]) -> None:
    """Wait until ``condition`` holds (at most 2 s)."""
    deadline = time.monotonic() + 2
    while not condition():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.01)


def test_the_focused_window_and_its_process_come_from_kwin(started: tuple[FocusTracker, FakeKWin]) -> None:
    tracker, kwin = started

    assert tracker.window() == Window(handle="{game-uuid}", title="Dofus", process="Dofus.x64")
    (script,) = kwin.loaded.values()
    assert "workspace.windowActivated.connect(report)" in script


def test_every_focus_change_is_followed(started: tuple[FocusTracker, FakeKWin]) -> None:
    tracker, kwin = started

    kwin.report(*TERMINAL_REPORT)
    assert tracker.window() == Window(handle="{konsole-uuid}", title=TERMINAL_REPORT[2], process="konsole")

    kwin.report("", "", "")  # nothing focused
    assert tracker.window() == NO_WINDOW


def test_a_lost_connection_means_no_window(started: tuple[FocusTracker, FakeKWin]) -> None:
    tracker, kwin = started

    kwin.reports_bus().inbox.put(OSError("connection closed"))

    _until(lambda: tracker.window() == NO_WINDOW)  # an old report is not trusted any more


@pytest.mark.parametrize(
    "values, interface, method",
    [
        (TERMINAL_REPORT, "org.example.Other", "focus"),  # another interface
        (TERMINAL_REPORT, kwin_focus.INTERFACE, "other"),  # another method
        (("{konsole-uuid}", "200"), kwin_focus.INTERFACE, "focus"),  # too few values
        (("{konsole-uuid}", 200, "Konsole"), kwin_focus.INTERFACE, "focus"),  # not a string
    ],
    ids=["interface", "method", "too-few", "not-text"],
)
def test_other_calls_are_ignored(
    started: tuple[FocusTracker, FakeKWin], values: tuple[object, ...], interface: str, method: str
) -> None:
    tracker, kwin = started

    kwin.report(*values, interface=interface, method=method)

    assert tracker.window().handle == "{game-uuid}"


# ---------------------------------------------------------------- the cursor
def _cursor(kwin: FakeKWin, x: str, y: str, width: str = "2048", height: str = "1152") -> None:
    """Have the script report the cursor, in KWin's logical units."""
    kwin.report(x, y, width, height, method="pointer")


def test_the_cursor_comes_from_kwin_in_screen_pixels(started: tuple[FocusTracker, FakeKWin]) -> None:
    tracker, kwin = started
    (script,) = kwin.loaded.values()
    assert "workspace.cursorPosChanged.connect(pointer)" in script
    assert tracker.pointer(2560, 1440) is None  # nothing reported yet: unknown, not (0, 0)

    # A 2560 × 1440 screen at 125 %, so KWin counts 2048 × 1152
    _cursor(kwin, "1024", "576")
    assert tracker.pointer(2560, 1440) == (1280, 720)
    _cursor(kwin, "230.4", "0")
    assert tracker.pointer(2560, 1440) == (288, 0)
    _cursor(kwin, "2048", "1152")  # the far edge stays on the screen
    assert tracker.pointer(2560, 1440) == (2559, 1439)
    _cursor(kwin, "100", "50", "2560", "1440")  # not scaled
    assert tracker.pointer(2560, 1440) == (100, 50)


@pytest.mark.parametrize(
    "values",
    [
        ("left", "0", "2048", "1152"),
        ("nan", "0", "2048", "1152"),
        ("10", "inf", "2048", "1152"),
        ("10", "20", "0", "1152"),  # no screen
        ("10", "20", "2048", "-1152"),
        ("10", "20", "2048"),  # too few values
        (10, 20, 2048, 1152),  # not text
    ],
    ids=["text", "nan", "inf", "zero-size", "negative-size", "too-few", "not-text"],
)
def test_odd_cursor_reports_are_ignored(started: tuple[FocusTracker, FakeKWin], values: tuple[object, ...]) -> None:
    tracker, kwin = started
    _cursor(kwin, "1024", "576")

    kwin.report(*values, method="pointer")

    assert tracker.pointer(2560, 1440) == (1280, 720)
    assert tracker.window().handle == "{game-uuid}"  # the focus is untouched


def test_the_running_tracker_tells_the_virtual_mouse_where_the_cursor_is(
    started: tuple[FocusTracker, FakeKWin],
) -> None:
    tracker, kwin = started
    _cursor(kwin, "1024", "576")

    assert kwin_focus.cursor(2560, 1440) == (1280, 720)
    tracker.stop()

    assert kwin_focus.cursor(2560, 1440) is None  # no automation run: unknown
    assert tracker.pointer(2560, 1440) is None


def test_a_lost_connection_also_forgets_the_cursor(started: tuple[FocusTracker, FakeKWin]) -> None:
    tracker, kwin = started
    _cursor(kwin, "1024", "576")

    kwin.reports_bus().inbox.put(OSError("connection closed"))

    _until(lambda: tracker.pointer(2560, 1440) is None)


def test_a_tracker_that_could_not_start_is_not_asked_for_the_cursor(proc: Path) -> None:
    assert FocusTracker.start(_no_bus, proc=proc, wait=0.05) is None
    assert FocusTracker.running is None


def test_stop_unloads_the_script_and_releases_everything(started: tuple[FocusTracker, FakeKWin]) -> None:
    tracker, kwin = started
    (script_path,) = [Path(str(body[0])) for _, _, method, body in kwin.calls if method == "loadScript"]
    (receiving,) = [thread for thread in threading.enumerate() if thread.name == "kwin-focus"]
    assert receiving.daemon  # it can never keep the program from exiting

    tracker.stop()
    tracker.stop()  # twice is harmless

    assert kwin.loaded == {}
    assert all(bus.closed for bus in kwin.buses)
    assert not script_path.parent.exists()
    assert not receiving.is_alive()
    assert tracker.window() == NO_WINDOW


def test_stop_also_works_once_kwin_is_gone(started: tuple[FocusTracker, FakeKWin]) -> None:
    tracker, kwin = started
    (script_path,) = [Path(str(body[0])) for _, _, method, body in kwin.calls if method == "loadScript"]
    kwin.gone = True  # the script went with it: there is nothing left to unload

    tracker.stop()  # no error: the automation is ending anyway

    assert not script_path.parent.exists()
    assert tracker.window() == NO_WINDOW


def test_kwin_may_number_the_script_0(proc: Path) -> None:
    kwin = FakeKWin(load_result=0)  # KWin answers -1 when it refuses a script; 0 is a loaded one

    tracker = FocusTracker.start(kwin.connect, proc=proc)

    assert tracker is not None
    try:
        assert tracker.window().process == "Dofus.x64"
    finally:
        tracker.stop()


def test_a_script_left_by_a_crash_is_unloaded_by_the_next_run(proc: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    kwin = FakeKWin()
    with monkeypatch.context() as earlier:
        earlier.setattr(os, "getpid", lambda: 1)  # the run that crashed was another process
        crashed = FocusTracker.start(kwin.connect, proc=proc)
    assert crashed is not None
    (left,) = kwin.loaded.values()  # it crashed: never stopped

    tracker = FocusTracker.start(kwin.connect, proc=proc)
    assert tracker is not None
    try:
        assert len(kwin.loaded) == 1 and left not in kwin.loaded.values()
    finally:
        tracker.stop()
        crashed.stop()  # only its thread is left


def _no_bus() -> FakeBus:
    """No session bus can be reached."""
    raise OSError("no session bus")


@pytest.mark.parametrize(
    "kwin, connect_fails",
    [
        (FakeKWin(), True),  # no D-Bus session
        (FakeKWin(load_result=RuntimeError("org.freedesktop.DBus.Error.ServiceUnknown")), False),  # not KDE
        (FakeKWin(load_result=-1), False),  # KWin refused the script
        (FakeKWin(first=None), False),  # the script never reports
    ],
    ids=["no-dbus", "not-kde", "refused", "silent"],
)
def test_without_kwin_reports_the_focus_stays_unknown(proc: Path, kwin: FakeKWin, connect_fails: bool) -> None:
    tracker = FocusTracker.start(_no_bus if connect_fails else kwin.connect, proc=proc, wait=0.05)

    assert tracker is None
    assert kwin.loaded == {}  # nothing left in KWin
    assert all(bus.closed for bus in kwin.buses)


def test_process_names(proc: Path) -> None:
    assert process_name("100", proc) == "Dofus.x64"
    assert process_name("999", proc) == ""  # gone, or not readable
    assert process_name("", proc) == ""  # KWin did not know it


def test_the_script_names_its_destination_safely() -> None:
    assert 'callDBus(":1.42", "/", "org.dofusprofits.Focus", "focus"' in kwin_script(":1.42")
    assert r'callDBus("a\"b",' in kwin_script('a"b')
