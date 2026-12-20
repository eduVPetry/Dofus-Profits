"""The questions the window asks: a yes or no, and a new server's name."""

from __future__ import annotations

from collections.abc import Callable

import pytest
from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox, QWidget

from app.views.questions import ServerNameDialog, confirm


def _answer(act: Callable[[QMessageBox], None]) -> None:
    """Act on the message box opened next."""

    def answer() -> None:
        box = QApplication.activeModalWidget()
        assert isinstance(box, QMessageBox)
        act(box)

    QTimer.singleShot(0, answer)


@pytest.mark.parametrize(("safe", "chosen"), [(True, True), (False, False)])
def test_enter_answers_yes_unless_it_takes_something_away(qt: QApplication, safe: bool, chosen: bool) -> None:
    seen: list[tuple[str, str, list[str], object]] = []

    def enter(box: QMessageBox) -> None:
        buttons = [button.text() for button in box.buttons()]
        primary = [button.text() for button in box.buttons() if button.property("role") == "primary"]
        seen.append((box.text(), box.informativeText(), sorted(buttons), primary))
        QTest.keyClick(box, Qt.Key.Key_Return)

    _answer(enter)
    assert confirm(QWidget(), "Server", "Remove it?\n\nIts prices stay.", "Remove", safe=safe) is chosen

    main = ["Remove"] if safe else []
    assert seen == [("Remove it?", "Its prices stay.", ["Cancel", "Remove"], main)]


def test_escape_refuses_and_the_other_button_can_be_named(qt: QApplication) -> None:
    names: list[str] = []

    def escape(box: QMessageBox) -> None:
        names.extend(sorted(button.text() for button in box.buttons()))
        QTest.keyClick(box, Qt.Key.Key_Escape)

    _answer(escape)
    assert confirm(QWidget(), "Prices", "Type them?", "Type them", no="Skip") is False
    assert names == ["Skip", "Type them"]


def test_a_refused_server_name_is_corrected_rather_than_typed_again(qt: QApplication) -> None:
    dialog = ServerNameDialog("a/b", "A name cannot have a /.")
    dialog.show()
    assert dialog.problem.isVisible() and dialog.edit.property("tone") == "loss"
    assert dialog.edit.selectedText() == "a/b"

    QTest.keyClicks(dialog.edit, " Draco ")

    assert dialog.name == "Draco"
    assert dialog.problem.isHidden() and dialog.edit.property("tone") is None
    QTest.keyClick(dialog.edit, Qt.Key.Key_Return)
    assert dialog.result() == QDialog.DialogCode.Accepted


def test_an_empty_server_name_cannot_be_added(qt: QApplication) -> None:
    dialog = ServerNameDialog("", None)
    dialog.show()
    assert dialog.problem.isHidden() and not dialog.add.isEnabled()
    QTest.keyClicks(dialog.edit, "  ")
    assert not dialog.add.isEnabled()
    QTest.keyClicks(dialog.edit, "x")
    assert dialog.add.isEnabled()
