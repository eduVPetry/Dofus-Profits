"""Market automation safety: no input to unrelated windows, and a reliable abort."""

from __future__ import annotations

from collections.abc import Callable

import pytest
from fakes import GAME, PROGRAM, FakeDesktop

from app.services import automation
from app.services.automation import AutomationAborted, AutomationUnavailable, Session, StopCause, Window, is_game_window

OTHER = Window(handle=3, title="Firefox")


class FakeTime:
    """A clock that moves only when slept on, so the waits take no real time."""

    def __init__(self) -> None:
        self.now = 0.0

    def sleep(self, seconds: float) -> None:
        """Move the clock forward."""
        self.now += seconds

    def monotonic(self) -> float:
        """The current fake time."""
        return self.now


def _session(desktop: FakeDesktop, time: FakeTime | None = None) -> tuple[Session, list[str]]:
    """A session on the fake desktop and clock, and the list of what it said."""
    said: list[str] = []
    time = time or FakeTime()
    return Session(desktop, say=said.append, sleep=time.sleep, monotonic=time.monotonic), said


def _never() -> bool:
    """A confirmation that fails the test if asked."""
    raise AssertionError("confirmation must not be asked when the focus can be verified")


# ---------------------------------------------------------------- start
def test_unavailable_system_sends_nothing_and_touches_nothing() -> None:
    desktop = FakeDesktop(problem_list=["Tesseract OCR not found", "sem DISPLAY"])
    session, _ = _session(desktop)

    with pytest.raises(AutomationUnavailable) as excinfo:
        session.start(_never)

    assert excinfo.value.problems == ["Tesseract OCR not found", "sem DISPLAY"]
    assert str(excinfo.value) == "Tesseract OCR not found; sem DISPLAY"  # as a traceback shows it
    assert not desktop.listening and desktop.clipboard_writes == []


def test_waits_until_the_user_clicks_the_game() -> None:
    desktop = FakeDesktop(focus_script=[PROGRAM, PROGRAM, OTHER, PROGRAM])  # then GAME
    session, said = _session(desktop)

    session.start(_never)

    assert session.focus_verifiable
    assert "Click the Dofus window" in said[0]
    session.checkpoint()  # game focused: input allowed


def test_the_programs_window_with_dofus_in_its_title_is_not_the_game() -> None:
    assert not is_game_window(PROGRAM)
    assert is_game_window(GAME)
    assert not is_game_window(OTHER)


def test_game_is_recognised_by_its_process_when_the_title_lacks_dofus() -> None:
    game = Window(handle=4, title="Xabraladora - Sacrier - 3.7.14.18 - Release", process="Dofus")
    assert is_game_window(game)
    assert not is_game_window(Window(handle=5, title="Notas - Release", process="notepad"))


def test_on_linux_the_game_is_its_process_dofus_x64() -> None:
    # Measured on Fedora with KDE under Wayland: process and title of the game
    assert is_game_window(Window(handle="{game}", title="Dofus", process="Dofus.x64"))
    assert is_game_window(Window(handle=6, title="", process="Dofus.exe"))  # under Wine


@pytest.mark.parametrize(
    "window",
    [
        Window(handle="{konsole}", title="Dofus-Profits : bash — Konsole", process="konsole"),  # another terminal
        Window(handle="{firefox}", title="Dofus Encyclopédie — Mozilla Firefox", process="firefox"),
        Window(handle=7, title="Dofus 3", process="notepad"),
        Window(handle=8, title="Dofus", process=""),  # X could not tell the process
    ],
)
def test_a_dofus_title_is_not_enough(window: Window) -> None:
    assert not is_game_window(window)


def test_a_window_titled_dofus_of_an_unknown_process_never_starts_the_session() -> None:
    desktop = FakeDesktop(focused=Window(handle=8, title="Dofus"))  # e.g. a browser, on an X without XRes
    session, _ = _session(desktop)

    with pytest.raises(AutomationAborted) as stopped:
        session.start(_never)
    assert stopped.value.cause is StopCause.FOCUS_NOT_GIVEN


def test_a_game_clicked_before_the_session_looked_starts_it_at_once() -> None:
    # Seen on KDE: the game was clicked during the startup checks, so it had the
    # focus when the session looked for the program's window; the session then waited 30 s for it in vain
    game = Window(handle="{game}", title="Dofus", process="Dofus.x64")
    desktop = FakeDesktop(focus_script=[game], focused=game)
    time = FakeTime()
    session, _ = _session(desktop, time)

    session.start(_never)

    session.checkpoint()  # input allowed
    assert time.now < 1


def test_the_programs_window_is_read_before_the_slow_checks() -> None:
    class ClickDuringChecks(FakeDesktop):
        """The user clicks the game while the checks run (creating the virtual devices takes seconds)."""

        def problems(self) -> list[str]:
            self.new_session = False  # from now on, the game has the focus
            self.focus.clear()
            return super().problems()

    desktop = ClickDuringChecks()
    time = FakeTime()
    session, _ = _session(desktop, time)

    session.start(_never)

    session.checkpoint()
    assert time.now < 1


def test_gives_up_when_the_game_never_gets_the_focus() -> None:
    desktop = FakeDesktop(focused=OTHER)
    time = FakeTime()
    session, _ = _session(desktop, time)

    with pytest.raises(AutomationAborted, match="did not get the focus") as stopped:
        session.start(_never)
    assert stopped.value.cause is StopCause.FOCUS_NOT_GIVEN
    assert time.now >= automation.FOCUS_WAIT_SECONDS


def test_unverifiable_focus_needs_confirmation() -> None:
    desktop = FakeDesktop(focus_script=[None], focused=None, tells_focus=False)  # macOS
    session, _ = _session(desktop)

    with pytest.raises(AutomationUnavailable, match="was not confirmed"):
        session.start(lambda: False)
    assert not desktop.listening


def test_unverifiable_focus_confirmed_gives_time_to_switch_windows() -> None:
    desktop = FakeDesktop(focus_script=[None], focused=None, tells_focus=False)
    time = FakeTime()
    session, said = _session(desktop, time)

    session.start(lambda: True)

    assert not session.focus_verifiable
    assert time.now >= automation.UNVERIFIED_START_DELAY_SECONDS
    assert "starts in" in said[-1]
    session.checkpoint()  # no focus check possible; the abort signals still apply


@pytest.mark.parametrize("failures", [1, 2, 5])
def test_a_focus_query_that_fails_at_first_is_asked_again(failures: int) -> None:
    # As a dialog closes the query may fail; the run then went on without any focus check
    desktop = FakeDesktop(focus_script=[None] * failures + [PROGRAM])
    session, _ = _session(desktop)

    session.start(_never)

    assert session.focus_verifiable
    desktop.focused = OTHER
    with pytest.raises(AutomationAborted) as stopped:
        session.checkpoint()
    assert stopped.value.cause is StopCause.FOCUS_LOST


def test_a_focus_that_stays_unknown_where_it_can_be_told_sends_nothing() -> None:
    desktop = FakeDesktop(focus_script=[None], focused=None)
    time = FakeTime()
    session, _ = _session(desktop, time)

    with pytest.raises(AutomationUnavailable, match="could not be checked"):
        session.start(_never)  # the player is not asked to go on unchecked

    assert not desktop.listening
    assert automation.FOCUS_RETRY_SECONDS <= time.now < automation.FOCUS_RETRY_SECONDS + 1


def test_a_focus_known_during_the_countdown_waits_for_the_game() -> None:
    desktop = FakeDesktop(focus_script=[None, None, None, OTHER, OTHER], tells_focus=False)  # then GAME
    time = FakeTime()
    session, said = _session(desktop, time)

    session.start(lambda: True)

    assert session.focus_verifiable
    assert time.now < automation.UNVERIFIED_START_DELAY_SECONDS
    assert "to start (waiting" in said[-1]
    desktop.focused = OTHER
    with pytest.raises(AutomationAborted):
        session.checkpoint()


@pytest.mark.parametrize("first", [GAME, OTHER], ids=["game", "other"])
def test_a_focus_known_during_an_unchecked_run_turns_the_checks_on(first: Window) -> None:
    desktop = FakeDesktop(focus_script=[None], focused=None, tells_focus=False)
    session, _ = _session(desktop)
    session.start(lambda: True)
    session.checkpoint()

    desktop.focused = first
    if first is GAME:
        session.checkpoint()
        desktop.focused = None  # unknown again: no longer good enough
    with pytest.raises(AutomationAborted) as stopped:
        session.checkpoint()
    assert stopped.value.cause is StopCause.FOCUS_LOST


# ---------------------------------------------------------------- abort signals
@pytest.fixture
def running() -> tuple[Session, FakeDesktop]:
    """A session already started, with the game focused."""
    desktop = FakeDesktop()
    session, _ = _session(desktop)
    session.start(_never)
    return session, desktop


def test_abort_key_stops_at_the_next_checkpoint(running: tuple[Session, FakeDesktop]) -> None:
    session, desktop = running
    desktop.press_abort_key()
    with pytest.raises(AutomationAborted, match="F8") as stopped:
        session.checkpoint()
    assert stopped.value.cause is StopCause.ABORT_KEY


@pytest.mark.parametrize("position", [(0, 0), (5, 5), (3, 0)])
def test_mouse_in_the_corner_aborts(running: tuple[Session, FakeDesktop], position: tuple[int, int]) -> None:
    session, desktop = running
    desktop.position = position
    with pytest.raises(AutomationAborted, match="corner") as stopped:
        session.checkpoint()
    assert stopped.value.cause is StopCause.CORNER


def test_mouse_near_but_outside_the_corner_does_not_abort(running: tuple[Session, FakeDesktop]) -> None:
    session, desktop = running
    desktop.position = (6, 0)
    session.checkpoint()


@pytest.mark.parametrize("focused", [OTHER, PROGRAM, Window(0, ""), None], ids=["other", "program", "none", "unknown"])
def test_losing_the_game_focus_aborts(running: tuple[Session, FakeDesktop], focused: Window | None) -> None:
    session, desktop = running
    desktop.focused = focused
    with pytest.raises(AutomationAborted, match="lost the focus") as stopped:
        session.checkpoint()
    assert stopped.value.cause is StopCause.FOCUS_LOST


def test_pause_honours_the_abort_signals() -> None:
    desktop = FakeDesktop()
    time = FakeTime()
    session, _ = _session(desktop, time)
    session.start(_never)

    session.pause(0.2)
    assert time.now == pytest.approx(0.2)

    desktop.position = (0, 0)
    with pytest.raises(AutomationAborted):
        session.pause(10)


# ---------------------------------------------------------------- module-level session
def test_session_restores_the_clipboard_and_stops_listening() -> None:
    desktop = FakeDesktop(clipboard="anotação do usuário")

    with automation.session(desktop, _never):
        listening_during = desktop.listening

    assert listening_during
    assert not desktop.listening
    assert desktop.clipboard_writes == ["anotação do usuário"]


def test_closing_a_session_again_changes_nothing() -> None:
    desktop = FakeDesktop(clipboard="anotação do usuário")
    session, _ = _session(desktop)
    session.start(_never)

    session.close()
    session.close()

    assert not desktop.listening
    assert desktop.clipboard_writes == ["anotação do usuário"]  # put back once, not emptied after


def test_session_cleans_up_after_an_abort() -> None:
    desktop = FakeDesktop()

    with pytest.raises(AutomationAborted), automation.session(desktop, _never):
        desktop.press_abort_key()
        automation.checkpoint()

    assert not desktop.listening
    assert desktop.clipboard_writes == ["texto do usuário"]
    with pytest.raises(RuntimeError, match="outside"):
        automation.checkpoint()


@pytest.mark.parametrize("failing", ["listener", "clipboard"])
def test_a_cleanup_step_that_fails_does_not_skip_the_others(failing: str) -> None:
    class Failing(FakeDesktop):
        def listen_for_abort_key(self, key: str, on_press: Callable[[], None]) -> Callable[[], None] | None:
            stop = super().listen_for_abort_key(key, on_press)

            def fail() -> None:
                raise OSError("listener")

            return fail if failing == "listener" else stop

        def write_clipboard(self, text: str) -> None:
            super().write_clipboard(text)
            if failing == "clipboard":
                raise OSError("clipboard")

    desktop = Failing(clipboard="anotação do usuário")

    with pytest.raises(OSError, match=failing), automation.session(desktop, _never):
        pass

    assert desktop.clipboard_writes == ["anotação do usuário"]
    assert desktop.closed == 1


def test_the_backend_is_released_after_every_session() -> None:
    desktop = FakeDesktop()
    with automation.session(desktop, _never):
        assert desktop.closed == 0
    assert desktop.closed == 1

    unavailable = FakeDesktop(problem_list=["Tesseract OCR not found"])
    with pytest.raises(AutomationUnavailable), automation.session(unavailable, _never):
        pass
    assert unavailable.closed == 1  # also when it could not start


@pytest.mark.parametrize(
    "desktop",
    [FakeDesktop(problem_list=["sem DISPLAY"]), FakeDesktop(focus_script=[None], tells_focus=False)],
    ids=["unavailable", "confirmation-declined"],
)
def test_a_session_that_cannot_start_leaves_the_clipboard_alone(desktop: FakeDesktop) -> None:
    with pytest.raises(AutomationUnavailable), automation.session(desktop, lambda: False):
        pass

    assert desktop.clipboard_writes == []  # nothing was copied, so nothing is restored over the user's text


def test_unreadable_clipboard_is_not_overwritten() -> None:
    desktop = FakeDesktop(clipboard=None)
    with automation.session(desktop, _never):
        pass
    assert desktop.clipboard_writes == []


def test_unsupported_abort_key_is_announced() -> None:
    class NoKey(FakeDesktop):
        def listen_for_abort_key(self, key: str, on_press: Callable[[], None]) -> Callable[[], None] | None:
            return None

    session, said = _session(NoKey())
    session.start(_never)
    assert any("F8 key cannot be watched" in line for line in said)


def test_input_outside_a_session_is_refused() -> None:
    with pytest.raises(RuntimeError):
        automation.checkpoint()
    with pytest.raises(RuntimeError):
        automation.pause(0.1)


def test_sessions_cannot_be_nested() -> None:
    with automation.session(FakeDesktop(), _never):
        with pytest.raises(RuntimeError, match="nested"), automation.session(FakeDesktop(), _never):
            pass


def test_the_abort_key_chosen_is_the_one_watched_and_named() -> None:
    desktop = FakeDesktop()
    with pytest.raises(AutomationAborted, match="F12"):
        with automation.session(desktop, _never, abort_key="F12") as session:
            assert desktop.watched_key == "F12"
            desktop.press_abort_key()
            session.checkpoint()
