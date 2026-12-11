"""Errors nobody handled and the program's warnings, shown in the window."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")  # no screen needed; set before Qt loads

import logging
import sys
import threading
from collections.abc import Iterator

import pytest
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox, QWidget

from app.views.error_reports import ErrorReports, tell_startup_error

logger = logging.getLogger("app.services.notifier")


@pytest.fixture(scope="module")
def qt() -> Iterator[QApplication]:
    """The Qt application, made once for the module."""
    existing = QApplication.instance()
    yield existing if isinstance(existing, QApplication) else QApplication([])


@pytest.fixture(autouse=True)
def quiet_hooks(monkeypatch: pytest.MonkeyPatch) -> list[object]:
    """The hooks there were before, which must still be called: a console shows the error too."""
    called: list[object] = []
    monkeypatch.setattr(sys, "excepthook", lambda kind, error, trace: called.append(error))
    monkeypatch.setattr(threading, "excepthook", lambda args: called.append(args.exc_value))
    return called


class Shown:
    """A window with its error reports, and what they showed."""

    def __init__(self) -> None:
        self.window = QWidget()
        self.lines: list[str] = []
        self.reports = ErrorReports(self.window, self.lines.append)

    def boxes(self, parent: QWidget | None = None) -> list[QMessageBox]:
        """The message boxes open over ``parent`` (the window when none is given)."""
        QApplication.processEvents()
        return [box for box in (parent or self.window).findChildren(QMessageBox) if box.isVisible()]


@pytest.fixture
def shown(qt: QApplication) -> Iterator[Shown]:
    """The reports, installed for the test."""
    shown = Shown()
    with shown.reports.installed():
        yield shown
    for box in shown.boxes():
        box.done(0)


def _raise(error: BaseException) -> None:
    """Let ``error`` go unhandled, as from a button's click."""
    try:
        raise error
    except BaseException as raised:
        sys.excepthook(type(raised), raised, raised.__traceback__)


def test_an_error_nobody_handled_is_shown_with_its_details(shown: Shown, quiet_hooks: list[object]) -> None:
    error = ValueError("<b>C:\\Users\\jogador</b>")
    _raise(error)

    [box] = shown.boxes()
    assert box.text() == "An unexpected error happened."
    assert "ValueError: <b>C:\\Users\\jogador</b>" in box.informativeText()
    assert "Traceback" in box.detailedText() and "in _raise" in box.detailedText()
    assert shown.lines == ["An unexpected error happened: ValueError."]  # without the error's own text
    assert quiet_hooks == [error]


def test_an_error_in_another_thread_is_shown(shown: Shown, quiet_hooks: list[object]) -> None:
    thread = threading.Thread(target=lambda: 1 / 0)
    thread.start()
    thread.join()

    [box] = shown.boxes()
    assert "ZeroDivisionError" in box.informativeText()
    assert len(quiet_hooks) == 1


def test_an_error_the_program_logs_is_shown(shown: Shown) -> None:
    try:
        raise KeyError("Ferro")
    except KeyError:
        logger.exception("the price update failed")

    [box] = shown.boxes()
    assert "KeyError" in box.informativeText()


def test_a_warning_is_a_line_of_the_log(shown: Shown) -> None:
    logger.warning("Notification not sent: %s", "timeout")
    logger.info("not for the player")
    logging.getLogger("urllib3").warning("a library's own")

    assert shown.boxes() == []
    assert shown.lines == ["Notification not sent: timeout"]


def test_errors_open_one_message_box_at_a_time(shown: Shown) -> None:
    for text in ("first", "second"):
        _raise(ValueError(text))
    [box] = shown.boxes()
    assert "first" in box.informativeText()
    assert len(shown.lines) == 2  # the second one is in the log

    box.done(0)
    _raise(ValueError("third"))
    [box] = shown.boxes()
    assert "third" in box.informativeText()


def test_an_error_in_a_dialog_is_shown_over_it(shown: Shown) -> None:
    dialog = QDialog(shown.window)
    dialog.setModal(True)
    dialog.show()

    _raise(ValueError())

    [box] = shown.boxes(dialog)
    assert box.parentWidget() is dialog
    box.done(0)
    dialog.close()


def test_ctrl_c_is_not_an_error(shown: Shown, quiet_hooks: list[object]) -> None:
    _raise(KeyboardInterrupt())
    assert shown.boxes() == [] and shown.lines == []
    assert len(quiet_hooks) == 1


def test_failing_to_show_an_error_does_not_report_itself_again(
    qt: QApplication, capsys: pytest.CaptureFixture[str]
) -> None:
    window, attempts = QWidget(), []

    def broken(text: str) -> None:
        attempts.append(text)
        raise RuntimeError("no log")

    reports = ErrorReports(window, broken)
    with reports.installed():
        _raise(ValueError())
        for _ in range(3):
            qt.processEvents()
    assert len(attempts) == 1
    assert "no log" in capsys.readouterr().err


@pytest.mark.parametrize("console", [True, False])
def test_everything_is_put_back_at_the_end(qt: QApplication, monkeypatch: pytest.MonkeyPatch, console: bool) -> None:
    if not console:
        monkeypatch.setattr(sys, "stderr", None)  # as in a packaged window
    program = logging.getLogger("app")
    before = (sys.excepthook, threading.excepthook, list(program.handlers))
    window = QWidget()
    with ErrorReports(window, lambda text: None).installed():
        assert len(program.handlers) == len(before[2]) + (2 if console else 1)
        logger.warning("nothing breaks")
    assert (sys.excepthook, threading.excepthook, list(program.handlers)) == before


def test_an_error_at_start_is_told_before_there_is_a_window(qt: QApplication) -> None:
    texts: list[str] = []

    def close() -> None:
        box = QApplication.activeModalWidget()
        assert isinstance(box, QMessageBox)
        texts.append(box.informativeText())
        box.done(0)

    QTimer.singleShot(0, close)
    tell_startup_error(ValueError("no config"))
    assert "ValueError: no config" in texts[0]
