"""Focus under Wayland: X reports a stale window there, so KDE's window manager is
asked instead (app/services/kwin_focus.py); elsewhere the focus is unknown. KWin is faked here: tests never
load a script into the real desktop."""

from __future__ import annotations

import sys
from importlib import import_module
from types import SimpleNamespace
from typing import Any

import pytest

from app.services import auto, desktop, display_server, kwin_focus
from app.services.automation import Window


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
