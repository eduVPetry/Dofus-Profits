"""Safety layer around market automation: it must never click or type outside the game.

Rules enforced here, independently of the platform:

* Before the first input, the platform must pass a capability probe; otherwise
  ``AutomationUnavailable`` lists the problems and the caller falls back to
  manual entry.
* No input is sent until the game window has the focus. Where the focused
  window can be identified (Windows; an X11 session; a KDE or GNOME Wayland
  session), the session waits for the user to click the game; if that fails as
  the session starts, even when asked again, no input is sent. Only where no
  focused window can ever be identified (macOS) may the user confirm instead,
  and the checks start as soon as a focused window is known after all.
* Where the focused window can be identified, the game is recognised by its process name alone, so another
  window with "Dofus" in its title (a terminal, a browser tab) is never taken for it. A window whose
  process is unknown is not the game.
* Before **every** mouse or keyboard action, ``checkpoint()`` aborts when:
  the abort key was pressed; the mouse is in the top-left corner of the
  screen; or the game window lost the focus. The abort raises
  ``AutomationAborted``. Prices already read were saved one by one, so none is lost.
* The clipboard content from before the session is restored at the end.

The platform adapter (``Backend``) lives in ``app/services/desktop.py``.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from enum import Enum
from typing import Protocol

from ..models.config import ReadingOptions
from ..models.i18n import _

CORNER_MARGIN_PX = 5
FOCUS_WAIT_SECONDS = 30
UNVERIFIED_START_DELAY_SECONDS = 5
FOCUS_RETRY_SECONDS = 1.0  # how long a system that can tell the focus may fail to, e.g. as a dialog closes
POLL_SECONDS = 0.05
# The game's process name, in lower case: Dofus.exe on Windows (without the extension), Dofus.x64 on
# Linux, Dofus.exe under Wine
GAME_PROCESSES = frozenset({"dofus", "dofus.x64", "dofus.exe"})


def abort_help(key: str, *, corner: bool) -> str:
    """How the player stops the automation, said as it starts, ``key`` being the abort key; ``corner``: whether the mouse corner works."""
    if not corner:
        return _("To stop: the {key} key").format(key=key)
    return _("To stop: the {key} key, the mouse in the top left corner of the screen").format(key=key)


class StopCause(Enum):
    """Why the automation stopped: the player's own action, or something that happened to the game."""

    ABORT_KEY = "abort key"  # the player pressed the abort key
    CORNER = "corner"  # the player moved the mouse to the top-left corner
    FOCUS_NOT_GIVEN = "focus not given"  # the game was not clicked in time, as the reading was starting
    FOCUS_LOST = "focus lost"  # the game lost the focus during the reading: another window took it, or the player


class AutomationAborted(Exception):
    """The user (or a safety check) stopped the automation. No further input is sent."""

    def __init__(self, reason: str, cause: StopCause) -> None:
        super().__init__(reason)
        self.reason = reason
        self.cause = cause


class AutomationUnavailable(Exception):
    """Automation cannot run on this system right now. No input was sent."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems


@dataclass(frozen=True)
class Window:
    """A window as the platform reports it."""

    handle: object  # platform window id; 0 when no window of ours is focused
    title: str
    process: str = ""  # the process name, when known: Windows (without ".exe") and Linux


class Backend(Protocol):
    """What the safety layer needs from the platform; ``app/services/desktop.py`` provides it."""

    def problems(self) -> list[str]:
        """Capability probe: empty when input, screenshots, OCR and the clipboard are usable."""
        ...

    def can_tell_focus(self) -> bool:
        """Whether this system can tell the focused window, even if a query may fail."""
        ...

    def active_window(self) -> Window | None:
        """The focused window, or None when this system cannot tell, or failed to this time."""
        ...

    def pointer(self) -> tuple[int, int] | None:
        """Mouse position, or None when unknown."""
        ...

    def listen_for_abort_key(self, key: str, on_press: Callable[[], None]) -> Callable[[], None] | None:
        """Start listening for the abort key, ``key`` (one of ``ABORT_KEYS``). Returns a function that stops listening, or None if unsupported."""
        ...

    def read_clipboard(self) -> str | None:
        """The clipboard's text, or None when it holds none."""
        ...

    def write_clipboard(self, text: str) -> None:
        """Put ``text`` on the clipboard."""
        ...

    def close(self) -> None:
        """The session is over: release what finding the focus needed (e.g. KDE's focus reports)."""
        ...


def is_game_window(window: Window) -> bool:
    """True when ``window`` is the game's: its process alone decides."""
    # Never the title, even when the process is unknown: other windows may have "Dofus" in theirs (this
    # program's own, a terminal, a browser tab), and Dofus 3's title on Windows, "Character - Class -
    # version - Release", has no "Dofus" at all.
    return window.process.casefold() in GAME_PROCESSES


class Session:
    """One run of automated input, from the capability checks to the restored clipboard."""

    def __init__(
        self,
        backend: Backend,
        *,
        say: Callable[[str], None] = print,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
        abort_key: str = ReadingOptions().abort_key,
    ) -> None:
        self._backend = backend
        self._abort_key = abort_key
        self._say = say
        self._sleep = sleep
        self._monotonic = monotonic
        self._abort_reason: str | None = None
        self._game: Window | None = None
        self._stop_listener: Callable[[], None] | None = None
        self._saved_clipboard: str | None = None
        self.focus_verifiable = False

    # ---- lifecycle
    def start(self, confirm_unverifiable: Callable[[], bool]) -> None:
        """Check the platform, then wait for the user to give the game the focus.

        Raises AutomationUnavailable when input cannot be sent safely, or AutomationAborted when
        the game does not get the focus in time. Nothing is sent before this returns.
        """
        # First, while the focus is still where the user just answered a prompt: the checks below can
        # take seconds (the virtual devices on Wayland), and the user may click the game meanwhile.
        program = self._backend.active_window()
        problems = self._backend.problems()
        if problems:
            raise AutomationUnavailable(problems)

        self.focus_verifiable = program is not None or self._focus_found_on_retry()
        if not self.focus_verifiable:
            if self._backend.can_tell_focus():  # an error, not a limit of the system: never go on unchecked
                raise AutomationUnavailable([_("the window in focus could not be checked")])
            if not confirm_unverifiable():
                raise AutomationUnavailable([_("the window in focus cannot be checked and its use was not confirmed")])

        self._saved_clipboard = self._backend.read_clipboard()
        self._stop_listener = self._backend.listen_for_abort_key(self._abort_key, self._abort_key_pressed)
        if self._stop_listener is None:
            self._say(_("Warning: the {key} key cannot be watched on this system.").format(key=self._abort_key))

        self._hand_back_to_game()

    def _focus_found_on_retry(self) -> bool:
        """Ask for the focused window again for a moment, where the system can tell it."""
        if not self._backend.can_tell_focus():
            return False
        deadline = self._monotonic() + FOCUS_RETRY_SECONDS
        while self._backend.active_window() is None:
            if self._monotonic() >= deadline:
                return False
            self._sleep(POLL_SECONDS)
        return True

    def _hand_back_to_game(self) -> None:
        """Have the user click the game: waited for when the focus can be seen, else a short countdown."""
        if not self.focus_verifiable:
            self._say(
                _("Click the Dofus window now. The automation starts in {seconds} s. {how_to_stop}.").format(
                    seconds=UNVERIFIED_START_DELAY_SECONDS, how_to_stop=self._how_to_stop()
                )
            )
            self._count_down()
        if self.focus_verifiable:
            self._wait_for_game()

    def _count_down(self) -> None:
        """Give the user time to click the game; ends early if the focused window becomes known."""
        deadline = self._monotonic() + UNVERIFIED_START_DELAY_SECONDS
        while self._monotonic() < deadline:
            self._check_abort_signals()
            if self._backend.active_window() is not None:
                self.focus_verifiable = True
                return
            self._sleep(POLL_SECONDS)

    def _how_to_stop(self) -> str:
        """The ways to stop that work here: the mouse corner needs the cursor's position."""
        return abort_help(self._abort_key, corner=self._backend.pointer() is not None)

    def close(self) -> None:
        """Stop listening for the abort key, put back the clipboard's earlier content and release the
        backend. Each step runs even when an earlier one fails; the error is raised after the last."""
        stop_listener, self._stop_listener = self._stop_listener, None
        saved_clipboard, self._saved_clipboard = self._saved_clipboard, None
        try:
            if stop_listener is not None:
                stop_listener()
        finally:
            try:
                if saved_clipboard is not None:
                    self._backend.write_clipboard(saved_clipboard)
            finally:
                self._backend.close()

    def _wait_for_game(self) -> None:
        """Wait until the user clicks the game window, or raise when it takes too long."""
        self._say(
            _(
                "Click the Dofus window to start (waiting up to {seconds} s). {how_to_stop}, or take the "
                "focus away from the game."
            ).format(seconds=FOCUS_WAIT_SECONDS, how_to_stop=self._how_to_stop())
        )
        deadline = self._monotonic() + FOCUS_WAIT_SECONDS
        while True:
            self._check_abort_signals()
            window = self._backend.active_window()
            if window is not None and is_game_window(window):
                self._game = window
                return
            if self._monotonic() >= deadline:
                raise AutomationAborted(
                    _("the Dofus window did not get the focus within {seconds} s").format(seconds=FOCUS_WAIT_SECONDS),
                    StopCause.FOCUS_NOT_GIVEN,
                )
            self._sleep(POLL_SECONDS)

    # ---- checks
    def _abort_key_pressed(self) -> None:
        """Note the abort key; the next checkpoint raises."""
        # Called from the listener thread; the next checkpoint raises.
        self._abort_reason = _("{key} key pressed").format(key=self._abort_key)

    def _check_abort_signals(self) -> None:
        """Raise AutomationAborted if the abort key was pressed or the mouse is in the top-left corner."""
        if self._abort_reason is not None:
            raise AutomationAborted(self._abort_reason, StopCause.ABORT_KEY)
        position = self._backend.pointer()
        if position is not None and position[0] <= CORNER_MARGIN_PX and position[1] <= CORNER_MARGIN_PX:
            raise AutomationAborted(_("the mouse in the top left corner of the screen"), StopCause.CORNER)

    def checkpoint(self) -> None:
        """Call before every mouse or keyboard action."""
        self._check_abort_signals()
        active = self._backend.active_window()
        if self._game is None:
            if active is None:
                return  # the user confirmed going on without this check
            self.focus_verifiable = True  # known after all: checked from now on
            if is_game_window(active):
                self._game = active
                return
        if active is None or self._game is None or active.handle != self._game.handle:
            raise AutomationAborted(_("the Dofus window lost the focus"), StopCause.FOCUS_LOST)

    def pause(self, seconds: float) -> None:
        """Sleep while still honouring the abort signals."""
        deadline = self._monotonic() + seconds
        while True:
            self.checkpoint()
            remaining = deadline - self._monotonic()
            if remaining <= 0:
                return
            self._sleep(min(POLL_SECONDS, remaining))


_current: Session | None = None


@contextmanager
def session(
    backend: Backend,
    confirm_unverifiable: Callable[[], bool],
    say: Callable[[str], None] = print,
    *,
    abort_key: str = ReadingOptions().abort_key,
) -> Iterator[Session]:
    """Run automated input inside a checked session. Raises AutomationUnavailable or AutomationAborted.
    ``say`` shows the session's messages (click the game window…): the window shows them."""
    global _current
    if _current is not None:
        raise RuntimeError("automation sessions cannot be nested")
    active = Session(backend, say=say, abort_key=abort_key)
    try:
        active.start(confirm_unverifiable)
        _current = active
        yield active
    finally:
        _current = None
        active.close()


def _active() -> Session:
    """The running session; input outside one is a bug and raises."""
    if _current is None:
        raise RuntimeError("automated input outside an automation session")
    return _current


def checkpoint() -> None:
    """The running session's checkpoint: call before every mouse or keyboard action."""
    _active().checkpoint()


def pause(seconds: float) -> None:
    """Wait in the running session, still stopping at an abort signal."""
    _active().pause(seconds)
