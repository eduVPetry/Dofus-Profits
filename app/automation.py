"""Safety layer around market automation (Q-08, Q-09, INT-02).

Rules enforced here, independently of the platform:

* Before the first input, the platform must pass a capability probe; otherwise
  ``AutomationUnavailable`` lists the problems and the caller falls back to
  manual entry.
* No input is sent until the game window has the focus. Where the focused
  window can be identified (Windows; an X11 session; a KDE Wayland session,
  through KDE's window manager), the session waits for the user to click the
  game. Where it cannot, the user must confirm first.
* The game is recognised by its process name where that is known (Windows, KDE
  Wayland), so another window with "Dofus" in its title (a terminal, a browser
  tab) is never taken for it; by its title elsewhere.
* Before **every** mouse or keyboard action, ``checkpoint()`` aborts when:
  the abort key was pressed; the mouse is in the top-left corner of the
  screen; or the game window lost the focus. The abort raises
  ``AutomationAborted``. Prices already read were saved one by one (REL-02).
* The clipboard content from before the session is restored at the end.

The platform adapter (``Backend``) lives in ``app/desktop.py``.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Protocol

ABORT_KEY_LABEL = "F8"
CORNER_MARGIN_PX = 5
FOCUS_WAIT_SECONDS = 30
UNVERIFIED_START_DELAY_SECONDS = 5
POLL_SECONDS = 0.05
GAME_TITLE_MARKER = "dofus"
# The game's process name, in lower case: Dofus.exe on Windows (without the extension), Dofus.x64 on Linux
GAME_PROCESSES = frozenset({"dofus", "dofus.x64"})

ABORT_HELP = f"Para interromper: tecla {ABORT_KEY_LABEL}, mouse no canto superior esquerdo da tela"


class AutomationAborted(Exception):
    """The user (or a safety check) stopped the automation. No further input is sent."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class AutomationUnavailable(Exception):
    """Automation cannot run on this system right now. No input was sent."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems


@dataclass(frozen=True)
class Window:
    handle: object  # platform window id; 0 when no window of ours is focused
    title: str
    process: str = ""  # the process name, when known: Windows (without ".exe") and KDE Wayland


class Backend(Protocol):
    def problems(self) -> list[str]:
        """Capability probe: empty when input, screenshots, OCR and the clipboard are usable."""
        ...

    def active_window(self) -> Window | None:
        """The focused window, or None when this system cannot tell."""
        ...

    def pointer(self) -> tuple[int, int] | None:
        """Mouse position, or None when unknown."""
        ...

    def listen_for_abort_key(self, on_press: Callable[[], None]) -> Callable[[], None] | None:
        """Start listening for the abort key. Returns a function that stops listening, or None if unsupported."""
        ...

    def read_clipboard(self) -> str | None: ...

    def write_clipboard(self, text: str) -> None: ...

    def close(self) -> None:
        """The session is over: release what finding the focus needed (e.g. KDE's focus reports)."""
        ...


def is_game_window(window: Window, terminal: Window) -> bool:
    # Where the process is known, it alone decides: other windows may have "Dofus" in their title too
    # (another terminal, a browser tab), and Dofus 3's title on Windows, "Character - Class - version -
    # Release", has no "Dofus" at all. It decides even for the window that had the focus when the session
    # began: the user may click the game before the session looks (the game is then recognised at once).
    if window.process:
        return window.process.casefold() in GAME_PROCESSES
    # Without it (X11), the title decides; the terminal running this program may have "Dofus" in its
    # title (e.g. the Dofus-Profits folder), so it is excluded by its handle.
    if window.handle == terminal.handle:
        return False
    return GAME_TITLE_MARKER in window.title.casefold()


class Session:
    def __init__(
        self,
        backend: Backend,
        *,
        say: Callable[[str], None] = print,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._backend = backend
        self._say = say
        self._sleep = sleep
        self._monotonic = monotonic
        self._abort_reason: str | None = None
        self._game: Window | None = None
        self._stop_listener: Callable[[], None] | None = None
        self._saved_clipboard: str | None = None
        self._terminal: Window | None = None
        self.focus_verifiable = False

    # ---- lifecycle
    def start(self, confirm_unverifiable: Callable[[], bool]) -> None:
        # First, while the focus is still where the user just answered a prompt: the checks below can
        # take seconds (the virtual devices on Wayland), and the user may click the game meanwhile.
        terminal = self._backend.active_window()
        problems = self._backend.problems()
        if problems:
            raise AutomationUnavailable(problems)

        self.focus_verifiable = terminal is not None
        if terminal is None and not confirm_unverifiable():
            raise AutomationUnavailable(["não é possível verificar a janela em foco e o uso não foi confirmado"])

        self._saved_clipboard = self._backend.read_clipboard()
        self._stop_listener = self._backend.listen_for_abort_key(self._abort_key_pressed)
        if self._stop_listener is None:
            self._say(f"Aviso: a tecla {ABORT_KEY_LABEL} não pode ser monitorada neste sistema.")

        self._terminal = terminal
        self._hand_back_to_game()

    def _hand_back_to_game(self) -> None:
        if self._terminal is not None:
            self._wait_for_game(self._terminal)
        else:
            self._say(
                f"Clique na janela do Dofus agora. A automação começa em {UNVERIFIED_START_DELAY_SECONDS} s. "
                f"{ABORT_HELP}."
            )
            self.pause(UNVERIFIED_START_DELAY_SECONDS)

    @contextmanager
    def user_turn(self) -> Iterator[None]:
        """Let the user type in the terminal mid-session; no input is sent until the game has the focus again."""
        self._game = None
        yield
        self._hand_back_to_game()

    def close(self) -> None:
        if self._stop_listener is not None:
            self._stop_listener()
            self._stop_listener = None
        if self._saved_clipboard is not None:
            self._backend.write_clipboard(self._saved_clipboard)
            self._saved_clipboard = None
        self._backend.close()

    def _wait_for_game(self, terminal: Window) -> None:
        self._say(
            f"Clique na janela do Dofus para começar (aguardando até {FOCUS_WAIT_SECONDS} s). "
            f"{ABORT_HELP} ou tirar o foco do jogo."
        )
        deadline = self._monotonic() + FOCUS_WAIT_SECONDS
        while True:
            self._check_abort_signals()
            window = self._backend.active_window()
            if window is not None and is_game_window(window, terminal):
                self._game = window
                return
            if self._monotonic() >= deadline:
                raise AutomationAborted(f"a janela do Dofus não recebeu o foco em {FOCUS_WAIT_SECONDS} s")
            self._sleep(POLL_SECONDS)

    # ---- checks
    def _abort_key_pressed(self) -> None:
        # Called from the listener thread; the next checkpoint raises.
        self._abort_reason = f"tecla {ABORT_KEY_LABEL} pressionada"

    def _check_abort_signals(self) -> None:
        if self._abort_reason is not None:
            raise AutomationAborted(self._abort_reason)
        position = self._backend.pointer()
        if position is not None and position[0] <= CORNER_MARGIN_PX and position[1] <= CORNER_MARGIN_PX:
            raise AutomationAborted("mouse no canto superior esquerdo da tela")

    def checkpoint(self) -> None:
        """Call before every mouse or keyboard action."""
        self._check_abort_signals()
        if self._game is not None:
            active = self._backend.active_window()
            if active is None or active.handle != self._game.handle:
                raise AutomationAborted("a janela do Dofus perdeu o foco")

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
def session(backend: Backend, confirm_unverifiable: Callable[[], bool]) -> Iterator[Session]:
    """Run automated input inside a checked session. Raises AutomationUnavailable or AutomationAborted."""
    global _current
    if _current is not None:
        raise RuntimeError("automation sessions cannot be nested")
    active = Session(backend)
    try:
        active.start(confirm_unverifiable)
        _current = active
        yield active
    finally:
        _current = None
        active.close()


def _active() -> Session:
    if _current is None:
        raise RuntimeError("automated input outside an automation session")
    return _current


def checkpoint() -> None:
    _active().checkpoint()


def pause(seconds: float) -> None:
    _active().pause(seconds)
