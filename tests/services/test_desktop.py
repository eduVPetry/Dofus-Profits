"""Focus under Wayland: X reports a stale window there, so KDE's window manager is
asked instead (app/services/kwin_focus.py), or on GNOME X once it has passed a check; elsewhere the focus is unknown. KWin is faked here: tests never
load a script into the real desktop."""

from __future__ import annotations

import sys
import threading
from collections.abc import Iterator
from importlib import import_module
from types import SimpleNamespace
from typing import Any

import pytest

from app.services import auto, clipboard, desktop, display_server, kwin_focus, uinput_input
from app.services.automation import AutomationAborted, AutomationUnavailable, Session, StopCause, Window


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux only")
@pytest.mark.parametrize(
    ("wayland_display", "session_type", "expected"),
    [
        ("wayland-1", "wayland", True),
        ("wayland-0", None, True),
        (None, "wayland", True),
        (None, "x11", False),
        (None, None, False),
    ],
)
def test_wayland_session(
    monkeypatch: pytest.MonkeyPatch, wayland_display: str | None, session_type: str | None, expected: bool
) -> None:
    for name, value in (("WAYLAND_DISPLAY", wayland_display), ("XDG_SESSION_TYPE", session_type)):
        if value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, value)
    assert display_server.wayland_session() is expected


class FakeTracker:
    """A KWin focus tracker that always reports the game."""

    def __init__(self) -> None:
        self.stopped = False

    def window(self) -> Window:
        """The game, as KWin reports it."""
        return Window(handle="{game}", title="Dofus", process="Dofus.x64")

    def pointer(self, width: int, height: int) -> tuple[int, int] | None:
        """A cursor position, known only for the test's screen size."""
        return (2, 3) if (width, height) == (2560, 1440) else None

    def stop(self) -> None:
        """Note that the tracker was stopped."""
        self.stopped = True


@pytest.fixture
def wayland(monkeypatch: pytest.MonkeyPatch) -> desktop.DesktopBackend:
    """A desktop backend under a Wayland session, where asking X fails the test."""
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-1")
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "KDE")
    backend = desktop.DesktopBackend()
    monkeypatch.setattr(backend, "_x11_active_window", lambda: pytest.fail("X must not be asked under Wayland"))
    return backend


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux only")
def test_under_wayland_without_kwin_the_focus_is_unknown(
    monkeypatch: pytest.MonkeyPatch, wayland: desktop.DesktopBackend
) -> None:
    starts: list[object] = []
    monkeypatch.setattr(kwin_focus.FocusTracker, "start", lambda connect: starts.append(connect))

    assert wayland.active_window() is None
    assert wayland.active_window() is None
    assert len(starts) == 1  # a desktop without KWin is asked once per session, not at every checkpoint


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux only")
def test_under_kde_wayland_kwin_tells_the_focus_until_the_session_ends(
    monkeypatch: pytest.MonkeyPatch, wayland: desktop.DesktopBackend
) -> None:
    trackers: list[FakeTracker] = []

    def start(connect: object) -> FakeTracker:
        trackers.append(FakeTracker())
        return trackers[-1]

    monkeypatch.setattr(kwin_focus.FocusTracker, "start", start)

    assert wayland.active_window() == Window(handle="{game}", title="Dofus", process="Dofus.x64")
    wayland.close()

    assert trackers[0].stopped
    wayland.active_window()  # the next session asks KWin again
    assert len(trackers) == 2


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux only")
def test_under_kde_wayland_the_corner_check_reads_kwins_cursor(
    monkeypatch: pytest.MonkeyPatch, wayland: desktop.DesktopBackend
) -> None:
    monkeypatch.setattr(kwin_focus.FocusTracker, "start", lambda connect: FakeTracker())
    screen = SimpleNamespace(screen_width=2560, screen_height=1440, mouse=None)  # the virtual mouse is not asked
    monkeypatch.setattr(auto, "_get_gui", lambda: screen)

    assert wayland.pointer() == (2, 3)


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux only")
def test_under_wayland_without_kwin_the_cursor_is_unknown(
    monkeypatch: pytest.MonkeyPatch, wayland: desktop.DesktopBackend
) -> None:
    # The virtual mouse only knows where it put the cursor: that is not where the user put it
    monkeypatch.setattr(kwin_focus.FocusTracker, "start", lambda connect: None)
    monkeypatch.setattr(auto, "_get_gui", lambda: pytest.fail("the virtual mouse must not be asked"))

    assert wayland.pointer() is None


# ---------------------------------------------------------------- Wayland without KWin
X_GAME = Window(handle=7, title="Dofus", process="Dofus.x64")
NO_X_WINDOW = Window(handle=0, title="")  # a native Wayland window has the focus


@pytest.fixture
def gnome(monkeypatch: pytest.MonkeyPatch) -> tuple[desktop.DesktopBackend, list[Window | None]]:
    """A backend on GNOME under Wayland, and the windows X reports in turn (the last one repeats)."""
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-1")
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "ubuntu:GNOME")
    monkeypatch.setattr(kwin_focus.FocusTracker, "start", lambda connect: None)
    monkeypatch.setattr(desktop, "X_FOCUS_SECONDS", 0.0)
    monkeypatch.setattr(desktop, "X_POLL_SECONDS", 0.0)
    screen = SimpleNamespace(screenshot=lambda bbox: None)
    monkeypatch.setattr(auto, "_get_gui", lambda: screen)
    monkeypatch.setattr(auto, "ask_tesseract", lambda option: "tesseract 5")
    monkeypatch.setattr(uinput_input, "problem", lambda: None)
    monkeypatch.setattr(clipboard, "problem", lambda: None)
    monkeypatch.setattr(clipboard, "paste", lambda: "")
    backend = desktop.DesktopBackend()
    reports: list[Window | None] = []
    monkeypatch.setattr(backend, "_x11_active_window", lambda: reports.pop(0) if len(reports) > 1 else reports[0])
    # Watching keys needs a real display
    monkeypatch.setattr(backend, "listen_for_abort_key", lambda key, on_press: lambda: None)
    return backend, reports


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux only")
def test_on_gnome_x_tells_the_focus_and_losing_it_stops_the_run(
    gnome: tuple[desktop.DesktopBackend, list[Window | None]],
) -> None:
    backend, reports = gnome
    said: list[str] = []
    session = Session(backend, say=said.append, sleep=lambda seconds: None)
    reports[:] = [NO_X_WINDOW, NO_X_WINDOW, NO_X_WINDOW, X_GAME]

    session.start()

    session.checkpoint()  # the game has the focus: input allowed
    assert "F8" in said[0] and "corner" not in said[0]  # only the ways to stop that work there
    reports[:] = [NO_X_WINDOW]
    with pytest.raises(AutomationAborted) as stopped:
        session.checkpoint()
    assert stopped.value.cause is StopCause.FOCUS_LOST


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux only")
@pytest.mark.parametrize("report", [X_GAME, Window(1, "Dofus Profits"), None], ids=["stale", "program", "unknown"])
def test_on_gnome_nothing_is_sent_when_x_fails_the_check(
    gnome: tuple[desktop.DesktopBackend, list[Window | None]], report: Window | None
) -> None:
    backend, reports = gnome
    reports[:] = [report]
    session = Session(backend, say=lambda text: None, sleep=lambda seconds: None)

    with pytest.raises(AutomationUnavailable, match="could not be checked"):
        session.start()

    reports[:] = [NO_X_WINDOW]
    assert backend.active_window() is None  # the check is made once, as the session starts
    backend.close()
    assert backend.active_window() == NO_X_WINDOW  # and again in the next session


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux only")
@pytest.mark.parametrize("name", ["KDE", "sway", ""])
def test_on_other_wayland_desktops_nothing_is_sent(
    gnome: tuple[desktop.DesktopBackend, list[Window | None]], monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    backend, reports = gnome
    reports[:] = [NO_X_WINDOW]  # even an X that seems right is not trusted there
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", name)

    with pytest.raises(AutomationUnavailable, match="could not be checked"):
        Session(backend, say=lambda text: None).start()


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux only")
def test_each_session_checks_the_screen_size(
    gnome: tuple[desktop.DesktopBackend, list[Window | None]], monkeypatch: pytest.MonkeyPatch
) -> None:
    backend, reports = gnome
    reports[:] = [NO_X_WINDOW]
    asked: list[bool] = []
    monkeypatch.setattr(auto, "refresh_screen_size", lambda: asked.append(True))

    assert backend.problems() == []
    assert asked == [True]


# ---------------------------------------------------------------- the abort key
class FakeListener(threading.Thread):
    """pynput's key listener: a thread that ends when it fails; waiting for one not ready never ends."""

    failing = ""  # "before" or "after" it says it is ready; "stuck": it never does

    def __init__(self, on_press: object) -> None:
        super().__init__(daemon=True)
        self.ready = threading.Event()
        self.over = threading.Event()

    def run(self) -> None:
        """Watch the keys until stopped, unless it fails."""
        if self.failing == "before":
            return
        if self.failing != "stuck":
            self.ready.set()
        if self.failing != "after":
            self.over.wait(10)

    def wait(self) -> None:
        """Wait until it is ready."""
        self.ready.wait()

    def stop(self) -> None:
        """Stop watching; like pynput's, it never returns when the listener was not ready."""
        assert self.ready.is_set(), "pynput would wait here forever"
        self.over.set()


@pytest.fixture
def listener(monkeypatch: pytest.MonkeyPatch) -> Iterator[type[FakeListener]]:
    """pynput (which needs a display just to be imported) replaced by a fake."""
    keyboard = SimpleNamespace(Key=SimpleNamespace(f8="f8"), Listener=FakeListener)
    monkeypatch.setitem(sys.modules, "pynput", SimpleNamespace(keyboard=keyboard))
    monkeypatch.setitem(sys.modules, "pynput.keyboard", keyboard)
    monkeypatch.setattr(desktop, "KEYS_START_SECONDS", 0.3)
    yield FakeListener


def test_the_abort_key_is_watched_until_stopped(listener: type[FakeListener]) -> None:
    stop = desktop.DesktopBackend().listen_for_abort_key("F8", lambda: None)
    assert stop is not None
    stop()


@pytest.mark.parametrize("failing", ["before", "after", "stuck"])
def test_an_abort_key_that_cannot_be_watched_is_reported(
    listener: type[FakeListener], monkeypatch: pytest.MonkeyPatch, failing: str
) -> None:
    monkeypatch.setattr(listener, "failing", failing)
    assert desktop.DesktopBackend().listen_for_abort_key("F8", lambda: None) is None  # the session then warns


# ---------------------------------------------------------------- the jeepney connection, with real jeepney messages
class FakeConnection:
    """jeepney's blocking connection, without a bus."""

    unique_name = ":1.42"

    def __init__(self, jeepney: Any) -> None:
        self.jeepney = jeepney
        self.sent: list[Any] = []
        self.incoming: list[Any] = []
        self.closed = False
        self.reply: Any = None

    def send_and_get_reply(self, message: Any, *, timeout: float | None = None) -> Any:
        """Record the call and answer it with ``reply``."""
        self.sent.append(message)
        return self.reply(message)

    def receive(self, *, timeout: float | None = None) -> Any:
        """The next incoming message; a timeout when there is none."""
        if not self.incoming:
            raise TimeoutError
        return self.incoming.pop(0)

    def send(self, message: Any) -> None:
        """Record a message sent."""
        self.sent.append(message)

    def close(self) -> None:
        """Note that the connection was closed."""
        self.closed = True


@pytest.fixture
def jeepney_bus(monkeypatch: pytest.MonkeyPatch) -> tuple[Any, FakeConnection, Any]:
    """The real ``_JeepneyBus`` on a fake connection, with jeepney itself."""
    jeepney = pytest.importorskip("jeepney")
    connection = FakeConnection(jeepney)

    monkeypatch.setattr("jeepney.io.blocking.open_dbus_connection", lambda bus: connection)
    return desktop._JeepneyBus(), connection, jeepney


def test_the_jeepney_bus_calls_kwin_and_reads_its_reply(jeepney_bus: tuple[Any, FakeConnection, Any]) -> None:
    bus, connection, jeepney = jeepney_bus
    connection.reply = lambda message: jeepney.new_method_return(message, "i", (3,))

    assert bus.name == ":1.42"
    assert bus.call("/Scripting", "org.kde.kwin.Scripting", "loadScript", "ss", ("/tmp/a.js", "p")) == (3,)
    (sent,) = connection.sent
    fields = sent.header.fields
    assert fields[jeepney.HeaderFields.destination] == "org.kde.KWin"
    assert fields[jeepney.HeaderFields.member] == "loadScript"
    assert sent.body == ("/tmp/a.js", "p")


def test_the_jeepney_bus_raises_on_an_error_reply(jeepney_bus: tuple[Any, FakeConnection, Any]) -> None:
    bus, connection, jeepney = jeepney_bus
    connection.reply = lambda message: jeepney.new_error(message, "org.freedesktop.DBus.Error.ServiceUnknown")

    with pytest.raises(import_module("jeepney.wrappers").DBusErrorResponse):
        bus.call("/Scripting", "org.kde.kwin.Scripting", "unloadScript", "s", ("p",))


def test_the_jeepney_bus_answers_and_returns_each_report(jeepney_bus: tuple[Any, FakeConnection, Any]) -> None:
    bus, connection, jeepney = jeepney_bus
    report = jeepney.new_method_call(
        jeepney.DBusAddress("/", bus_name=":1.42", interface=kwin_focus.INTERFACE),
        "focus",
        "sss",
        ("{g}", "1", "Dofus"),
    )
    signal = jeepney.new_signal(
        jeepney.DBusAddress("/org/freedesktop/DBus", interface="org.freedesktop.DBus"), "NameAcquired"
    )
    connection.incoming = [report, signal]

    assert bus.next_call(0.1) == (kwin_focus.INTERFACE, "focus", ("{g}", "1", "Dofus"))
    assert [m.header.message_type for m in connection.sent] == [jeepney.MessageType.method_return]  # answered
    assert bus.next_call(0.1) is None  # a signal is not a report
    assert bus.next_call(0.1) is None  # nothing came in time
    bus.close()
    assert connection.closed


# ---------------------------------------------------------------- macOS
def test_on_macos_nothing_is_sent_nor_the_screen_asked_for(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(auto, "_get_gui", lambda: pytest.fail("the screen, mouse and keyboard must not be used"))
    monkeypatch.setattr(clipboard, "paste", lambda: pytest.fail("the clipboard must not be read"))

    with pytest.raises(AutomationUnavailable) as excinfo:
        Session(desktop.DesktopBackend(), say=lambda text: None).start()

    assert excinfo.value.problems == ["prices can be read from the game only on Windows and Linux"]
