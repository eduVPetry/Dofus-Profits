"""The window as a whole: data files it cannot show, its size and keys, its dialogs, and what it remembers
for the next run. Each part of it has a file of its own."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
import shiboken6
from fakes import SERVER, App
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QKeySequence
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog
from window_harness import (
    RANKED,
    RESOURCES,
    bought,
    choose_sort,
    open_window,
    resource_tab,
    select_item,
    select_resources,
)

from app.controllers.refresh import PriceRequest
from app.models import i18n
from app.models.config import TabChoices, load_config
from app.models.io_utils import DataFileWriteError
from app.models.languages import LANGUAGES
from app.models.path_utils import get_game_items_path, get_item_prices_path
from app.views import theme
from app.views import window as window_module
from app.views.preferences_dialog import PreferencesDialog
from app.views.price_dialogs import PriceDialog, PriceListDialog, ResourcePriceDialog
from app.views.settings_dialog import THRESHOLDS_TAB, SettingsDialog
from app.views.tips_dialog import TipsDialog
from app.views.window import RankingWindow


# ---------------------------------------------------------------- what it cannot show
def test_a_broken_data_file_is_reported_and_left_alone(qt: QApplication, app: App) -> None:
    path = get_item_prices_path(SERVER, "smith")
    path.write_text("{not json", encoding="utf-8")

    window = open_window(app)

    assert window.tab.table.shown() == {RANKED: ["Chapéu"]}  # the tailor's: only the smith's are not shown
    assert "Error in a data file" in window.statusBar().currentMessage()
    # Which file, the problem, and what to do about it
    lines = window.panel.log.toPlainText().splitlines()
    assert lines[0] == "Error in a data file. The data was not loaded, and the file below was not changed."
    assert lines[1] == f"File: {path}" and lines[2].startswith("Problem: ")
    assert lines[3] == "Fix the file, or put back a copy of it if you kept one."
    assert path.read_text(encoding="utf-8") == "{not json"


def test_without_professions_the_window_says_so(qt: QApplication, app: App) -> None:
    app.config.professions = []

    window = open_window(app)

    assert window.tab.table.shown() == {}
    assert "No server or profession" in window.statusBar().currentMessage()


def test_a_damaged_file_of_one_profession_leaves_the_others_shown(qt: QApplication, app: App) -> None:
    path = get_item_prices_path(SERVER, "tailor")
    path.write_text("{not json", encoding="utf-8")

    window = open_window(app)  # the smith's files are fine

    assert [window.tab.profession.itemData(i) for i in range(window.tab.profession.count())] == ["smith"]
    assert window.tab.table.shown()[RANKED] == ["D", "A", "B", "C"]
    assert bought(window) == [("Ferro", "1")]  # with All professions, of those read
    assert f"File: {path}" in window.panel.log.toPlainText()
    assert "Error in a data file" in window.statusBar().currentMessage()
    assert path.read_text(encoding="utf-8") == "{not json"


def test_a_damaged_catalogue_shows_nothing_and_says_why(qt: QApplication, app: App) -> None:
    path = get_game_items_path("pt")
    path.write_text("{not json", encoding="utf-8")

    window = open_window(app)

    assert all(page.table.shown() == {} and page.profession.count() == 0 for page in window.pages.values())
    assert window.statusBar().currentMessage().startswith("Error in a data file")
    assert f"File: {path}" in window.panel.log.toPlainText()


# ---------------------------------------------------------------- its parts
def test_the_log_is_folded_away_until_something_is_written_in_it(qt: QApplication, app: App) -> None:
    window = open_window(app)
    window.show()

    assert window.panel.log.isHidden() and not window.panel.log_toggle.isChecked()

    window.panel.log.appendPlainText("Reading the Equipment market…")

    assert not window.panel.log.isHidden() and window.panel.log_toggle.arrowType() == Qt.ArrowType.DownArrow

    window.panel.log_toggle.click()  # folded by the player

    assert window.panel.log.isHidden() and window.panel.log_toggle.arrowType() == Qt.ArrowType.RightArrow
    assert window.panel.log.toPlainText() == "Reading the Equipment market…"  # still there


def test_update_prices_is_the_main_action_and_the_band_holds_the_server(qt: QApplication, app: App) -> None:
    window = open_window(app)

    assert window.panel.update_prices.property("role") == "primary"
    band = window.header
    for widget in (window.servers.server, window.servers.add, window.servers.remove):
        assert widget.parentWidget() is band


def test_an_opened_box_shows_every_entry(dressed: QApplication, app: App) -> None:
    theme.apply(dressed, "dark", 100)
    window = open_window(app)
    window.show()
    for box in (window.tab.sort, window.tab.profession, window.servers.server):
        box.setFocus()  # as a click does: the list used to come out too short only then
        dressed.processEvents()
        box.showPopup()
        dressed.processEvents()
        bar = box.view().verticalScrollBar()
        hidden = bar.maximum() - bar.minimum()
        box.hidePopup()
        assert hidden == 0  # nothing left to scroll to


def test_the_window_fits_a_small_screen_in_every_language_at_the_largest_size(
    qt: QApplication, app: App, dressed: QApplication
) -> None:
    theme.load_fonts(dressed)
    theme.apply(dressed, "light", 160)
    for language in LANGUAGES:
        i18n.set_language(language)
        window = open_window(app)
        assert window.minimumSizeHint().width() <= 1366, language
        window.close()
    i18n.set_language("en")


# ---------------------------------------------------------------- the keyboard
def _keys(window: RankingWindow, keys: str, qt: QApplication) -> None:
    """Press ``keys`` (as Ctrl+F) in the window, on what has the focus."""
    QTest.keySequence(window, QKeySequence(keys))
    qt.processEvents()


def test_the_window_opens_ready_to_search_and_its_keys_do_the_rest(qt: QApplication, app: App) -> None:
    window = open_window(app)
    window.show()
    window.activateWindow()
    qt.processEvents()
    assert window.focusWidget() is window.tab.item_search

    _keys(window, "Ctrl+3", qt)
    assert window.tab.kind == "resources"
    _keys(window, "Ctrl+1", qt)
    assert window.tab.kind == "equipment"
    window.tab.item_search.setText("A")
    window.tab.table.setFocus()
    _keys(window, "Ctrl+F", qt)
    assert window.focusWidget() is window.tab.item_search and window.tab.item_search.selectedText() == "A"
    _keys(window, "Ctrl+L", qt)
    QTest.qWait(200)  # the button shows itself pressed for a moment, as a click on it would
    assert window.panel.log.isVisible()
    for button in (window.panel.update_prices, window.tab.update_selected):
        assert button.shortcut().toString() in button.toolTip()  # the keys are said where the button is


# ---------------------------------------------------------------- its dialogs
def test_a_closed_price_list_is_destroyed_at_once(qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch) -> None:
    # Left to the garbage collector, it could be destroyed while Qt goes through the window's children: a crash
    window = open_window(app)
    opened: list[PriceListDialog] = []
    real_exec = PriceListDialog.exec

    def close(dialog: PriceListDialog) -> int:
        opened.append(dialog)
        dialog.edits[0].setText("1500")
        QTimer.singleShot(0, dialog.accept)
        return real_exec(dialog)  # the real one: it is what leaves the dialog to Python

    monkeypatch.setattr(PriceListDialog, "exec", close)

    answers = window.updates.questions.ask_price_list("Price", "resources", [PriceRequest("Ferro", "Ferro", None)])

    assert answers == [1500]
    assert len(opened) == 1 and not shiboken6.isValid(opened[0])


@pytest.mark.parametrize("accepted", [True, False])
@pytest.mark.parametrize(
    ("dialog_class", "open_it"),
    [
        (PreferencesDialog, lambda window: window.menus.preferences_action.trigger()),
        (SettingsDialog, lambda window: window.settings.ask_settings(THRESHOLDS_TAB)),
        (TipsDialog, lambda window: window.menus.tips_action.trigger()),
        (PriceDialog, lambda window: window.tab.edit_prices.click()),
        (ResourcePriceDialog, lambda window: resource_tab(window).edit_prices.click()),
    ],
)
def test_no_dialog_is_left_after_closing(
    qt: QApplication,
    app: App,
    monkeypatch: pytest.MonkeyPatch,
    dialog_class: type[QDialog],
    open_it: Callable[[RankingWindow], object],
    accepted: bool,
) -> None:
    # Left in the window, each one took memory and was dressed again at every theme change
    app.write_config()
    app.write_resources(RESOURCES)
    window = open_window(app)
    select_item(window, "E")
    select_resources(window, ["Ferro"])
    opened: list[QDialog] = []
    real_exec = dialog_class.exec

    def close(dialog: QDialog) -> int:
        opened.append(dialog)
        QTimer.singleShot(0, dialog.accept if accepted else dialog.reject)
        return real_exec(dialog)  # the real one: it is what leaves the dialog to Python

    monkeypatch.setattr(dialog_class, "exec", close)

    open_it(window)

    assert len(opened) == 1 and not shiboken6.isValid(opened[0])
    assert window.findChildren(QDialog) == []


# ---------------------------------------------------------------- what is remembered for the next run
def test_the_window_remembers_its_size_and_each_tabs_choices(qt: QApplication, app: App) -> None:
    app.write_config()
    window = open_window(app)
    window.resize(780, 550)
    window.tab.profession.setCurrentIndex(window.tab.profession.findData("tailor"))
    window.tab.first_level.setValue(3)
    window.tab.last_level.setValue(40)
    choose_sort(window, "level")
    resources = resource_tab(window)
    resources.sort.setCurrentIndex(resources.sort.findData("min_price_or_cost"))
    resources.user_level.setValue(70)

    window.close()
    app.config = load_config()
    again = open_window(app)

    assert (again.width(), again.height()) == (780, 550)
    assert again.tab.profession.currentData() == "tailor"
    assert (again.tab.first_level.value(), again.tab.last_level.value()) == (3, 40)
    assert again.tab.chosen_sort().id == "level" and not again.tab.turned_around()
    assert resource_tab(again).chosen_sort().id == "min_price_or_cost"
    assert resource_tab(again).user_level.value() == 70


def test_a_remembered_profession_not_offered_yet_is_chosen_once_it_is(qt: QApplication, app: App) -> None:
    app.config.tabs = {"equipment": TabChoices(profession="tailor", sort="roi", turned=True)}
    window = open_window(app)
    assert window.tab.profession.currentData() == "tailor" and window.tab.turned_around()

    page = window.tab
    page.offer_professions(["smith"], every=False)  # its recipes are not there for now
    assert page.profession.currentData() == "smith" and page.choices().profession == "tailor"
    page.offer_professions(["smith", "tailor"], every=False)

    assert page.profession.currentData() == "tailor"


def test_closing_with_nothing_changed_writes_nothing(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    app.write_config()
    window = open_window(app)
    window.close()
    monkeypatch.setattr(window_module, "save_state", lambda config: pytest.fail("nothing changed"))

    window.close()


def test_choices_that_cannot_be_saved_do_not_keep_the_window_open(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def full_disk(config: object) -> None:
        raise DataFileWriteError(Path("config/state.yaml"), "disk full")

    monkeypatch.setattr(window_module, "save_state", full_disk)
    window = open_window(app)
    window.show()

    assert window.close()

    assert "were not saved for next time" in caplog.text
