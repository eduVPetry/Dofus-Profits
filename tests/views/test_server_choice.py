"""The server chosen on the band: adding one to the list and taking one off it, and the dialogs that ask."""

from __future__ import annotations

from pathlib import Path

import pytest
from fakes import SERVER, App
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox
from window_harness import open_window

from app.controllers import servers as server_controller
from app.models.config import load_config
from app.models.io_utils import DataFileWriteError
from app.models.path_utils import get_resource_prices_path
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


# ---------------------------------------------------------------- adding and removing servers
def _servers_shown(window: RankingWindow) -> list[str]:
    return [window.server.itemText(i) for i in range(window.server.count())]


def test_a_server_added_in_the_window_is_chosen_and_kept(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    app.write_config()
    window = open_window(app)
    asked: list[str | None] = []
    names = iter(["a/b", "DRACO", "  Hell Mina "])

    def answer(problem: str | None) -> str:
        asked.append(problem)
        return next(names)

    monkeypatch.setattr(window.servers, "ask_server_name", answer)

    window.add_server_button.click()

    # Each refused name asked again, saying why
    assert asked[0] is None
    assert asked[1] is not None and asked[1].startswith("Invalid server name")
    assert asked[2] == "Draco is already on the server list."
    assert _servers_shown(window) == ["Draco", "Hell Mina"] and window.server.currentData() == "hell mina"
    assert window.statusBar().currentMessage() == "Server Hell Mina added."
    assert load_config().servers == [SERVER, "hell mina"]


def test_adding_a_server_can_be_cancelled(qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch) -> None:
    window = open_window(app)
    monkeypatch.setattr(window.servers, "ask_server_name", lambda problem: None)

    window.add_server_button.click()

    assert _servers_shown(window) == ["Draco"] and app.config.servers == [SERVER]


def test_a_server_removed_in_the_window_keeps_its_prices(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    app.config.servers = [SERVER, "orukam"]
    app.write_config()
    window = open_window(app)
    before = get_resource_prices_path(SERVER).read_bytes()
    questions: list[str] = []

    def confirm(text: str) -> bool:
        questions.append(text)
        return True

    monkeypatch.setattr(window.servers, "confirm_server_removal", confirm)

    window.remove_server_button.click()  # the server chosen: Draco

    assert (
        "Its prices are not deleted" in questions[0]
        and str(server_controller.server_prices_dir(SERVER)) in questions[0]
    )
    assert _servers_shown(window) == ["Orukam"] and window.server.currentData() == "orukam"
    assert window.statusBar().currentMessage() == "Server Draco removed from the list."
    assert load_config().servers == ["orukam"]
    assert get_resource_prices_path(SERVER).read_bytes() == before


def test_removing_a_server_in_the_window_asks_first_and_keeps_the_last_one(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    app.config.servers = [SERVER, "orukam"]
    window = open_window(app)
    monkeypatch.setattr(window.servers, "confirm_server_removal", lambda text: False)

    window.remove_server_button.click()

    assert _servers_shown(window) == ["Draco", "Orukam"] and app.config.servers == [SERVER, "orukam"]

    app.config.servers = [SERVER]
    window = open_window(app)
    monkeypatch.setattr(window.servers, "confirm_server_removal", lambda text: pytest.fail("not asked"))

    window.remove_server_button.click()

    assert window.statusBar().currentMessage() == "The only server on the list cannot be removed."
    assert _servers_shown(window) == ["Draco"]


def test_a_server_list_that_cannot_be_saved_is_not_changed_in_the_window(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    def full_disk(config: object) -> None:
        raise DataFileWriteError(Path("config/state.yaml"), "disco cheio")

    app.config.servers = [SERVER, "orukam"]
    window = open_window(app)
    monkeypatch.setattr(server_controller, "save_state", full_disk)
    monkeypatch.setattr(window.servers, "ask_server_name", lambda problem: "Hell Mina")
    monkeypatch.setattr(window.servers, "confirm_server_removal", lambda text: True)

    window.add_server_button.click()
    assert window.statusBar().currentMessage().startswith("The server list was not saved")
    window.remove_server_button.click()

    assert window.statusBar().currentMessage().startswith("The server list was not saved")
    assert _servers_shown(window) == ["Draco", "Orukam"] and app.config.servers == [SERVER, "orukam"]


def test_an_error_in_the_status_bar_is_marked(qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch) -> None:
    window = open_window(app)
    ordinary = window.status.shows_error

    def full_disk(config: object) -> None:
        raise DataFileWriteError(Path("config/state.yaml"), "disk full")

    monkeypatch.setattr(server_controller, "save_state", full_disk)
    monkeypatch.setattr(window.servers, "ask_server_name", lambda problem: "Hell Mina")
    window.add_server_button.click()

    assert (ordinary, window.status.shows_error) == (False, True)
    assert "disk full" in window.status.currentMessage()
