"""Typing the prices of one item and its ingredients: each is saved as it is confirmed, and its name
copied to be searched in the market."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fakes import SERVER, TYPED_PRICES, App, numbers_in, ts
from pyperclip import PyperclipException
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QFocusEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QPushButton
from window_harness import INCOMPLETE, RANKED, open_window, select_item, type_price

from app.controllers.refresh import PriceRequest
from app.models import price_book
from app.models.io_utils import DataFileWriteError, save_by_id
from app.models.numbers import format_kamas, group_thousands
from app.models.path_utils import get_item_prices_path, get_resource_prices_path
from app.models.price_book import PriceBook
from app.services import clipboard
from app.views.price_dialogs import PriceDialog, PriceListDialog
from app.views.ranking_table import NAME, PRICE
from app.views.window import RankingWindow


# ---------------------------------------------------------------- each price, as it is confirmed
def _files() -> tuple[bytes, bytes]:
    """Both price files' bytes, to check that nothing was written."""
    return get_item_prices_path(SERVER, "smith").read_bytes(), get_resource_prices_path(SERVER).read_bytes()


def _dialog(qt: QApplication, app: App, item: str = "E") -> PriceDialog:
    """E's dialog, open: E has no price, and its recipe is Ferro ×100."""
    window = open_window(app)
    assert window.tab.data is not None
    dialog = PriceDialog(window.tab.data, app.id(item), game_language="pt")
    dialog.show()
    qt.processEvents()
    return dialog


def test_each_price_is_saved_as_soon_as_it_is_confirmed(qt: QApplication, app: App) -> None:
    dialog = _dialog(qt, app)
    sell, ferro = dialog.fields
    assert (sell.name, ferro.name) == ("E", "Ferro")  # the price, then each ingredient

    type_price(qt, sell, "1,500")  # Enter

    assert app.items("smith")["E"] == {"price": 1500, "time_updated": ts(0)}  # before the next price is typed
    assert ferro.edit.hasFocus()  # Enter goes on to the next price
    assert (sell.status.text(), sell.edit.placeholderText()) == ("saved", "current: 1,500\u00a0₭")

    type_price(qt, ferro, "7", Qt.Key.Key_Tab)  # leaving the field confirms it too

    assert app.resources()["Ferro"] == {"price": 7, "time_updated": ts(0)}
    assert dialog.saved == ["E", "Ferro"]


def test_an_item_price_typed_for_an_ingredient_is_its_resource_price_too(qt: QApplication, app: App) -> None:
    app.write_recipes("tailor", {"Chapéu": {"level": 5, "recipe": {"E": 2}}})  # E is manufactured and used
    dialog = _dialog(qt, app)

    type_price(qt, dialog.fields[0], "1500")

    assert app.resources()["E"] == {"price": 1500, "time_updated": ts(0)}


def test_a_price_typed_for_a_manufactured_ingredient_is_its_item_price_too(qt: QApplication, app: App) -> None:
    app.write_recipes("smith", {"E": {"level": 15, "recipe": {"Ferro": 100}}, "G": {"level": 20, "recipe": {"E": 2}}})
    dialog = _dialog(qt, app, "G")
    _sell, ingredient = dialog.fields

    type_price(qt, ingredient, "1500")

    assert app.items("smith")["E"] == {"price": 1500, "time_updated": ts(0)}


def test_a_price_typed_for_another_professions_item_is_its_item_price_there(qt: QApplication, app: App) -> None:
    app.write_recipes("tailor", {"Chapéu": {"level": 5, "recipe": {"E": 2}}})  # the smith manufactures E
    window = open_window(app)
    window.tab.profession.setCurrentIndex(1)  # tailor
    assert window.tab.data is not None
    dialog = PriceDialog(window.tab.data, app.id("Chapéu"), game_language="pt")
    dialog.show()
    qt.processEvents()

    type_price(qt, dialog.fields[1], "1500")

    assert app.items("smith")["E"] == {"price": 1500, "time_updated": ts(0)}  # the smith's file
    assert "E" not in app.items("tailor")


def test_a_price_typed_for_an_item_no_recipe_uses_is_not_a_resource_price(qt: QApplication, app: App) -> None:
    dialog = _dialog(qt, app)

    type_price(qt, dialog.fields[0], "1500")

    assert list(app.resources()) == ["Ferro"]


def test_confirming_the_same_text_again_saves_nothing_new(qt: QApplication, app: App) -> None:
    dialog = _dialog(qt, app)
    sell = dialog.fields[0]
    type_price(qt, sell, "1500")
    app.clock.advance(hours=1)

    sell.edit.setFocus()
    QTest.keyClick(sell.edit, Qt.Key.Key_Return)

    assert app.items("smith")["E"]["time_updated"] == ts(0)
    assert dialog.saved == ["E"]


def test_an_invalid_price_is_refused_and_asked_again_without_touching_the_others(qt: QApplication, app: App) -> None:
    dialog = _dialog(qt, app)
    sell, ferro = dialog.fields
    resources_before = get_resource_prices_path(SERVER).read_bytes()

    type_price(qt, sell, "1500")
    type_price(qt, ferro, "1.5")  # not a whole number of kamas

    assert ferro.edit.hasFocus()  # asked again
    assert ferro.status.text() == "invalid, not saved"
    assert not dialog.error.isHidden() and "Ferro" in dialog.error.text()
    assert get_resource_prices_path(SERVER).read_bytes() == resources_before
    assert app.items("smith")["E"]["price"] == 1500  # the price typed before stays saved

    type_price(qt, ferro, "15")

    assert (ferro.status.text(), dialog.error.isHidden()) == ("saved", True)
    assert app.resources()["Ferro"]["price"] == 15


def test_an_empty_field_keeps_the_price(qt: QApplication, app: App) -> None:
    dialog = _dialog(qt, app)
    ferro = dialog.fields[1]
    before = _files()

    type_price(qt, ferro, "")
    type_price(qt, ferro, "   ")

    assert _files() == before
    assert dialog.saved == []
    assert ferro.edit.placeholderText() == "current: 1\u00a0₭"


def test_closing_saves_what_was_typed_and_not_confirmed(qt: QApplication, app: App) -> None:
    dialog = _dialog(qt, app)
    dialog.fields[0].edit.setText("2000")  # typed, Enter not pressed

    close = dialog.findChild(QPushButton)  # Fechar
    assert close is not None
    close.click()

    assert not dialog.isVisible()
    assert app.items("smith")["E"]["price"] == 2000
    assert dialog.saved == ["E"]


def test_closing_with_an_invalid_price_stays_open_once_to_say_so(qt: QApplication, app: App) -> None:
    dialog = _dialog(qt, app)
    dialog.fields[1].edit.setText("abc")
    before = _files()

    QTest.keyClick(dialog, Qt.Key.Key_Escape)

    assert dialog.isVisible() and "Ferro" in dialog.error.text()

    QTest.keyClick(dialog, Qt.Key.Key_Escape)

    assert not dialog.isVisible()
    assert _files() == before


def test_prices_saved_meanwhile_by_another_window_are_kept(qt: QApplication, app: App) -> None:
    ouro = app.add_item("Ouro", "resources")
    dialog = _dialog(qt, app)  # loaded before the other window saves
    PriceBook.items(get_item_prices_path(SERVER, "smith")).set_price(app.id("A"), 999)
    PriceBook.resources(get_resource_prices_path(SERVER)).set_price(ouro, 50)
    sell, ferro = dialog.fields

    type_price(qt, sell, "1500")
    type_price(qt, ferro, "7")

    assert (app.items("smith")["A"]["price"], app.items("smith")["E"]["price"]) == (999, 1500)
    assert (app.resources()["Ouro"]["price"], app.resources()["Ferro"]["price"]) == (50, 7)


def test_an_item_without_recipe_only_asks_its_price(qt: QApplication, app: App) -> None:
    app.write_items("smith", {"Avulso": {"price": 10, "time_updated": ts(1)}})

    assert [field.name for field in _dialog(qt, app, "Avulso").fields] == ["Avulso"]


# ---------------------------------------------------------------- prices that cannot be saved
def test_a_price_that_could_not_be_saved_is_saved_by_confirming_it_again(qt: QApplication, app: App) -> None:
    dialog = _dialog(qt, app)
    ferro = dialog.fields[1]
    path = get_resource_prices_path(SERVER)
    good = path.read_bytes()
    path.write_text("{damaged", encoding="utf-8")

    type_price(qt, ferro, "15")

    assert dialog.isVisible() and ferro.edit.hasFocus()
    assert ferro.status.text() == "not saved" and not dialog.error.isHidden()
    assert path.read_text(encoding="utf-8") == "{damaged"

    path.write_bytes(good)  # the file is fixed
    QTest.keyClick(ferro.edit, Qt.Key.Key_Return)  # the same text

    assert not dialog.isVisible()  # saved, in the last field
    assert (ferro.status.text(), dialog.error.isHidden()) == ("saved", True)
    assert app.resources()["Ferro"]["price"] == 15
    assert dialog.saved == ["Ferro"]


def test_closing_tries_again_to_save_a_price_that_could_not_be_saved(qt: QApplication, app: App) -> None:
    dialog = _dialog(qt, app)
    path = get_resource_prices_path(SERVER)
    good = path.read_bytes()
    path.write_text("{damaged", encoding="utf-8")
    type_price(qt, dialog.fields[1], "15")

    path.write_bytes(good)
    QTest.keyClick(dialog, Qt.Key.Key_Escape)

    assert not dialog.isVisible()
    assert app.resources()["Ferro"]["price"] == 15
    assert dialog.saved == ["Ferro"]


def test_a_price_that_cannot_be_saved_keeps_the_dialog_open_only_once(qt: QApplication, app: App) -> None:
    dialog = _dialog(qt, app)
    ferro = dialog.fields[1]
    get_resource_prices_path(SERVER).write_text("{damaged", encoding="utf-8")
    type_price(qt, ferro, "15")

    QTest.keyClick(dialog, Qt.Key.Key_Escape)

    assert dialog.isVisible() and not dialog.error.isHidden()

    type_price(qt, ferro, "16")
    QTest.keyClick(dialog, Qt.Key.Key_Escape)

    assert dialog.isVisible()  # another price: it keeps the dialog open once too

    QTest.keyClick(dialog, Qt.Key.Key_Escape)

    assert not dialog.isVisible()
    assert dialog.saved == []


def test_a_price_that_cannot_be_saved_is_said_and_the_others_are_kept(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    def resources_cannot_be_written(data: dict[int, Any], filename: Path) -> None:
        if filename.name == "resources.json":
            raise DataFileWriteError(filename, "disco cheio")
        save_by_id(data, filename)

    monkeypatch.setattr(price_book, "save_by_id", resources_cannot_be_written)
    dialog = _dialog(qt, app)
    sell, ferro = dialog.fields

    type_price(qt, sell, "1500")
    type_price(qt, ferro, "15")

    assert ferro.status.text() == "not saved" and ferro.edit.hasFocus()
    error = dialog.error.text()
    assert "resources.json" in error and "disco cheio" in error and "copy" in error
    assert app.items("smith")["E"]["price"] == 1500
    assert app.resources()["Ferro"]["price"] == 1
    assert dialog.saved == ["E"]


# ---------------------------------------------------------------- the names copied
def test_each_name_goes_to_the_clipboard_when_its_turn_comes(qt: QApplication, app: App, copied: list[str]) -> None:
    dialog = _dialog(qt, app)
    sell = dialog.fields[0]

    type_price(qt, sell, "1500")  # Enter: Ferro's turn
    assert copied == ["E", "Ferro"]  # each name copied before its price is asked

    # Back from the game to the same field: the clipboard is left alone
    focus_in = QFocusEvent(QEvent.Type.FocusIn, Qt.FocusReason.ActiveWindowFocusReason)
    QApplication.sendEvent(dialog.fields[1].edit, focus_in)
    assert copied == ["E", "Ferro"]


def test_the_dialog_says_which_name_was_copied(qt: QApplication, app: App, copied: list[str]) -> None:
    dialog = _dialog(qt, app)

    dialog.fields[1].edit.setFocus()
    qt.processEvents()

    assert copied[-1] == "Ferro"
    assert dialog.copied.isVisible() and dialog.copied.text() == "[Ferro] copied to the clipboard"


def test_enter_in_the_last_price_saves_it_and_closes_the_dialog(qt: QApplication, app: App, copied: list[str]) -> None:
    dialog = _dialog(qt, app)
    sell, ferro = dialog.fields

    type_price(qt, sell, "1500")
    assert dialog.isVisible() and ferro.edit.hasFocus()  # Enter: the next price
    type_price(qt, ferro, "abc")
    assert dialog.isVisible()  # refused: the dialog stays open to say so
    type_price(qt, ferro, "30")

    assert not dialog.isVisible() and dialog.result() == QDialog.DialogCode.Accepted
    assert dialog.saved == ["E", "Ferro"]


def test_items_of_one_name_are_shown_with_their_level_and_searched_by_their_name(
    qt: QApplication, app: App, copied: list[str]
) -> None:
    low = app.add_item("Gultar", "equipment", level=30)
    high = app.add_item("Gultar", "equipment", level=60)
    pa = app.add_item("Pá", "resources", level=1)
    app.add_item("Pá", "resources", level=40)
    app.write_recipes("tailor", {low: {"level": 30, "recipe": {pa: 2}}, high: {"level": 60, "recipe": {"Ferro": 2}}})
    app.write_items("tailor", {item: {"price": 900, "time_updated": ts(1)} for item in (low, high)})
    window = open_window(app)
    window.tab.profession.setCurrentIndex(1)  # tailor

    assert window.tab.table.shown() == {
        RANKED: ["Gultar (level 60)"],
        INCOMPLETE: ["Gultar (level 30)"],  # its Pá has no price yet
    }
    select_item(window, "Gultar (level 30)")
    assert window.tab.table.selected_item() == low
    assert window.tab.data is not None
    dialog = PriceDialog(window.tab.data, low, game_language="pt")
    dialog.show()
    qt.processEvents()
    assert dialog.windowTitle() == "Prices of [Gultar (level 30)]"
    assert [(field.name, field.shown) for field in dialog.fields] == [
        ("Gultar", "Gultar (level 30)"),
        ("Pá", "Pá (level 1)"),
    ]

    type_price(qt, dialog.fields[0], "1500")  # Enter: Pá's turn

    assert copied == ["Gultar", "Pá"]  # the market's search knows only the name
    assert dialog.saved == ["Gultar (level 30)"]
    assert app.items_by_id("tailor")[low]["price"] == 1500


def test_a_clipboard_that_cannot_be_used_is_said_and_typing_goes_on(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(text: str) -> None:
        raise PyperclipException("nenhum programa de área de transferência")

    monkeypatch.setattr(clipboard, "copy", fail)
    dialog = _dialog(qt, app)
    sell = dialog.fields[0]
    sell.edit.setFocus()
    qt.processEvents()

    assert "clipboard" in dialog.error.text() and not dialog.error.isHidden()

    type_price(qt, sell, "1500")
    assert app.items("smith")["E"]["price"] == 1500


# ---------------------------------------------------------------- the numbers as each language writes them
def _cell(window: RankingWindow, name: str, column: int) -> str:
    """The text of ``name``'s cell in ``column`` of the ranking."""
    for i in range(window.tab.table.topLevelItemCount()):
        header = window.tab.table.topLevelItem(i)
        assert header is not None
        for j in range(header.childCount()):
            row = header.child(j)
            if row is not None and row.text(NAME) == f"[{name}]":
                return row.text(column)
    raise AssertionError(f"{name} is not in the ranking")


@pytest.mark.parametrize("interface, game, refused, typed", TYPED_PRICES)
def test_prices_are_typed_and_shown_in_the_window_as_each_language_writes_them(
    qt: QApplication,
    app: App,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    interface: str,
    game: str,
    refused: str,
    typed: str,
) -> None:
    # The texts stay in English: only the numbers are this test's
    numbers_in(monkeypatch, interface)
    app.config.game_language = game
    app.name_in(game, {"E": "E", "Ferro": "Ferro"})
    grouped = group_thousands(1500)
    window = open_window(app)
    seen: list[object] = []

    def type_them(dialog: PriceDialog) -> int:
        sell = dialog.fields[0]
        sell.edit.setText(refused)
        seen.extend([dialog.confirm(sell), dialog.error.text()])
        sell.edit.setText(typed)
        seen.extend([dialog.confirm(sell), sell.edit.placeholderText()])
        dialog.reject()
        return dialog.result()

    monkeypatch.setattr(PriceDialog, "exec", type_them)
    select_item(window, "E")
    window.tab.edit_prices.click()

    assert seen[0] is False and f"(e.g. 1500 or {grouped})" in str(seen[1])  # refused, the example in the interface's
    assert seen[2:] == [True, f"current: {grouped}\u00a0₭"]
    assert app.items("smith")["E"]["price"] == 1500
    assert _cell(window, "E", PRICE) == format_kamas(1500)  # the ranking shows it in the interface's language

    def type_the_list(dialog: PriceListDialog) -> int:
        dialog.edits[0].setText(refused)
        dialog.accept()  # refused: it stays open
        seen.append(dialog.error.text())
        dialog.edits[0].setText(typed)
        dialog.accept()
        return dialog.result()

    monkeypatch.setattr(PriceListDialog, "exec", type_the_list)
    answers = window.updates.questions.ask_price_list("Price", "resources", [PriceRequest("Ferro", "Ferro", 1500)])

    assert f"(e.g. 1500 or {grouped})" in str(seen[-1])
    assert answers == [1500]


# ---------------------------------------------------------------- opened from the window
def test_saving_in_the_dialog_ranks_again(qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch) -> None:
    window = open_window(app)
    assert "E" in window.tab.table.shown()[INCOMPLETE]

    def type_and_close(dialog: PriceDialog) -> int:
        dialog.fields[0].edit.setText("5000")
        dialog.reject()  # closing saves it
        return dialog.result()

    monkeypatch.setattr(PriceDialog, "exec", type_and_close)
    select_item(window, "E")
    window.tab.edit_prices.click()

    assert INCOMPLETE not in window.tab.table.shown()
    assert window.tab.table.shown()[RANKED][0] == "E"  # profit 4800: the best


def test_editing_needs_an_item_selected(qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch) -> None:
    window = open_window(app)
    opened: list[str] = []

    def record(dialog: PriceDialog) -> int:
        opened.append(dialog.windowTitle())
        return 0  # closed without typing

    monkeypatch.setattr(PriceDialog, "exec", record)
    assert not window.tab.edit_prices.isEnabled()

    header = window.tab.table.topLevelItem(0)
    assert header is not None
    window.tab.table.setCurrentItem(header)  # a group header is not an item
    assert not window.tab.edit_prices.isEnabled()
    window.tab.open_price_dialog()
    assert opened == []

    select_item(window, "A")
    assert window.tab.edit_prices.isEnabled()
    window.tab.table.itemDoubleClicked.emit(window.tab.table.currentItem(), 0)
    assert opened == ["Prices of [A]"]


def test_enter_on_an_item_edits_its_prices(qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch) -> None:
    window = open_window(app)
    window.show()
    opened: list[str] = []

    def record(dialog: PriceDialog) -> int:
        opened.append(dialog.windowTitle())
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(PriceDialog, "exec", record)
    window.activateWindow()
    select_item(window, "A")
    window.tab.table.setFocus()
    qt.processEvents()
    QTest.keyClick(window.tab.table, Qt.Key.Key_Return)

    assert len(opened) == 1


def test_the_price_dialog_opens_on_the_first_price_and_ends_on_close(
    qt: QApplication, app: App, copied: list[str]
) -> None:
    dialog = _dialog(qt, app)

    first = dialog.fields[0].edit
    assert dialog.focusWidget() is first and copied == ["E"]
    for _field in dialog.fields:  # Tab: each price, then Close
        QTest.keyClick(dialog.focusWidget(), Qt.Key.Key_Tab)
    last = dialog.focusWidget()
    assert isinstance(last, QPushButton) and last.text() == "Close"
