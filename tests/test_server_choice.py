"""The dialogs that add a server and take one off the list: over the window, a refused name corrected."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")  # no screen needed; set before Qt loads

import pytest
from fakes import SERVER, App
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox

from app.models.config import load_config
from app.views.questions import ServerNameDialog
from app.views.window import RankingWindow


def test_the_dialogs_open_over_the_window_and_a_refused_name_comes_back(
    qt: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = App(monkeypatch)
    app.write_config()
    window = RankingWindow(app.config)
    over_the_window: list[bool] = []
    opened_with: list[tuple[str, bool]] = []  # the name in the field, and whether it says what is wrong
    names = iter(["a/b", "Hell Mina"])

    def type_a_name(dialog: ServerNameDialog) -> QDialog.DialogCode:
        over_the_window.append(dialog.parent() is window)
        opened_with.append((dialog.edit.text(), bool(dialog.problem.text())))
        dialog.edit.setText(next(names))
        return QDialog.DialogCode.Accepted

    def agree(box: QMessageBox) -> QMessageBox.StandardButton:
        over_the_window.append(box.parent() is window)
        return QMessageBox.StandardButton.Yes

    monkeypatch.setattr(ServerNameDialog, "exec", type_a_name)
    monkeypatch.setattr(QMessageBox, "exec", agree)

    window.add_server_button.click()

    assert opened_with == [("", False), ("a/b", True)]
    assert load_config().servers == [SERVER, "hell mina"]

    window.remove_server_button.click()  # the one added, now chosen

    assert load_config().servers == [SERVER]
    assert over_the_window == [True, True, True]
