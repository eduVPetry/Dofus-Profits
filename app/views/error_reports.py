"""Errors nobody handled, and the program's warnings, shown to the player in the window: started from
the packaged program or the application menu, it has no console where they could be read.

``ErrorReports`` receives both from any thread. A warning is one line in the window's log. An error
is a message box, whose Details button shows where it happened, and a line in the log without the
error's own text, which may hold the player's folders. On a console, both are still written there.
"""

from __future__ import annotations

import logging
import sys
import threading
import traceback
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from types import TracebackType

from PySide6.QtCore import QObject, Qt, Signal, Slot
from PySide6.QtWidgets import QApplication, QMessageBox, QWidget

from ..models.i18n import _

PROGRAM_LOGGER = "app"  # every module of the program logs under it; the libraries' own logs are not the player's


@dataclass(frozen=True)
class Problem:
    """What went wrong: a warning's ``text``, or an ``error``, with its ``details`` for a bug report."""

    text: str = ""
    error: BaseException | None = None
    details: str = ""


def _of_error(error: BaseException) -> Problem:
    """The problem that ``error`` is. Its details are written now, while its traceback is there."""
    return Problem(error=error, details="".join(traceback.format_exception(error)))


def error_box(problem: Problem, parent: QWidget | None) -> QMessageBox:
    """The message box that tells an error, with what to send in a bug report under Details."""
    error = problem.error
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Critical)
    box.setWindowTitle("Dofus Profits")
    # Plain: an error's text may look like HTML
    box.setTextFormat(Qt.TextFormat.PlainText)
    box.setText(_("An unexpected error happened."))
    box.setInformativeText(
        _("{error}\n\nIf it happens again, report it with the text under the details button.").format(
            error=f"{type(error).__name__}: {error}"
        )
    )
    box.setDetailedText(problem.details)
    return box


class _ToReports(logging.Handler):
    """Hands the program's log records, from warnings up, to the window."""

    def __init__(self, report: Callable[[Problem], None]) -> None:
        super().__init__(logging.WARNING)
        self._report = report

    def emit(self, record: logging.LogRecord) -> None:
        """Report one record: as an error when it carries one, else as a warning."""
        error = record.exc_info[1] if record.exc_info else None
        try:
            self._report(Problem(text=record.getMessage()) if error is None else _of_error(error))
        except Exception:  # as every handler: logging never raises
            self.handleError(record)


class ErrorReports(QObject):
    """Shows problems in ``window``, from any thread; ``say`` adds a line to the window's log."""

    _arrived = Signal(object)

    def __init__(self, window: QWidget, say: Callable[[str], None]) -> None:
        super().__init__(window)
        self._window = window
        self._say = say
        self._box: QMessageBox | None = None  # the error's message box while it is open
        # Queued even from the window's own thread: never a dialog in the middle of what failed
        self._arrived.connect(self._show, Qt.ConnectionType.QueuedConnection)

    def report(self, problem: Problem) -> None:
        """Show ``problem`` as soon as the window's thread is free."""
        self._arrived.emit(problem)

    @contextmanager
    def installed(self) -> Iterator[None]:
        """Meanwhile, show the errors nobody handled, in any thread, and what the program logs."""
        logger = logging.getLogger(PROGRAM_LOGGER)
        handlers: list[logging.Handler] = [_ToReports(self.report)]
        if sys.stderr is not None:  # with a handler of its own, the program's log no longer goes there by itself
            handlers.append(logging.StreamHandler())
        previous, previous_in_thread = sys.excepthook, threading.excepthook

        def uncaught(kind: type[BaseException], error: BaseException, trace: TracebackType | None) -> None:
            previous(kind, error, trace)
            if isinstance(error, Exception):  # not Ctrl+C
                self.report(_of_error(error))

        def uncaught_in_thread(args: threading.ExceptHookArgs) -> None:
            previous_in_thread(args)
            if isinstance(args.exc_value, Exception):
                self.report(_of_error(args.exc_value))

        for handler in handlers:
            logger.addHandler(handler)
        sys.excepthook, threading.excepthook = uncaught, uncaught_in_thread
        try:
            yield
        finally:
            sys.excepthook, threading.excepthook = previous, previous_in_thread
            for handler in handlers:
                logger.removeHandler(handler)

    @Slot(object)
    def _show(self, problem: Problem) -> None:
        """Show a problem, in the window's thread."""
        try:
            if problem.error is None:
                self._say(problem.text)
                return
            self._say(_("An unexpected error happened: {error}.").format(error=type(problem.error).__name__))
            if self._box is None:  # one at a time: an error that repeats must not pile them up
                self._open_box(problem)
        except Exception:  # reported, it would fail again, without end
            traceback.print_exc()  # writes nothing when there is no console

    def _open_box(self, problem: Problem) -> None:
        """Open the error's message box, without waiting for it to be closed."""
        # Over the dialog in use, if any: under it, it could not be answered
        box = error_box(problem, QApplication.activeModalWidget() or self._window)
        box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        # Without taking the focus, which would stop a reading that can go on
        box.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        box.finished.connect(self._box_closed)
        box.destroyed.connect(self._box_closed)  # with the dialog it was over
        self._box = box
        box.open()
        QApplication.alert(self._window)

    @Slot()
    def _box_closed(self) -> None:
        """The next error opens a message box again."""
        self._box = None


def tell_startup_error(error: Exception) -> None:
    """Tell an error that kept the window from opening, and wait for the player to close the message."""
    logging.getLogger(__name__).error("the window could not be opened", exc_info=error)
    error_box(_of_error(error), None).exec()
