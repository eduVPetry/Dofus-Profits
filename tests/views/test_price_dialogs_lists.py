"""Typing several prices in one form: the resources selected in their tab, and the list a price update
asks for."""

from __future__ import annotations

from functools import partial
from pathlib import Path

import pytest
from fakes import App, ts
from pyperclip import PyperclipException
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QFocusEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QFormLayout, QLabel
from window_harness import (
    RESOURCES,
    bought,
    cost_shown,
    open_window,
    resource_tab,
    select_resources,
    table_rows,
    type_price,
)

from app.controllers.refresh import PriceRequest
from app.models.io_utils import DataFileError
from app.services import clipboard
from app.views.price_dialogs import PriceListDialog, ResourcePriceDialog
from app.views.ranking_table import NAME


# ---------------------------------------------------------------- the resources selected
def test_the_resources_selected_are_edited_in_one_form(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    app.write_resources(RESOURCES)
    window = open_window(app)
    assert cost_shown(window, "A") == 40_000  # Ferro ×400 at 100
    opened: list[tuple[str, list[str]]] = []

    def type_and_close(dialog: ResourcePriceDialog) -> int:
        opened.append((dialog.windowTitle(), [field.shown for field in dialog.fields]))
        dialog.fields[0].edit.setText("30")  # Couro
        dialog.fields[1].edit.setText("2")  # Ferro
        dialog.reject()  # closing saves them
        return dialog.result()

    monkeypatch.setattr(ResourcePriceDialog, "exec", type_and_close)
    page = resource_tab(window)
    assert not page.edit_prices.isEnabled()  # nothing selected

    select_resources(window, ["Ferro", "Couro"])
    assert page.edit_prices.isEnabled()
    page.edit_prices.click()

    assert opened == [("Prices of 2 resources", ["Couro", "Ferro"])]  # as the table lists them
    assert (app.resources()["Couro"]["price"], app.resources()["Ferro"]["price"]) == (30, 2)
    assert bought(window)[:2] == [("Couro", "30"), ("Ferro", "2")]  # shown again
    assert cost_shown(window, "A") == 800  # and the items ranked again with the new price


def test_a_double_click_edits_that_resource(qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch) -> None:
    app.write_resources(RESOURCES)
    window = open_window(app)
    opened: list[str] = []

    def record(dialog: ResourcePriceDialog) -> int:
        opened.append(dialog.windowTitle())
        return 0  # closed without typing: nothing shown again

    monkeypatch.setattr(ResourcePriceDialog, "exec", record)
    page = resource_tab(window)
    row = table_rows(page.table)[2]  # Lã
    page.table.setCurrentItem(row)
    page.table.itemDoubleClicked.emit(row, NAME)
    assert opened == ["Price of [Lã]"]

    page.item_search.setText("madeira")  # Lã hidden: neither the button nor a double-click acts on it
    assert not page.edit_prices.isEnabled()
    page.open_price_dialog()
    assert opened == ["Price of [Lã]"]


def test_the_resource_form_types_as_the_items_dialog(qt: QApplication, app: App, copied: list[str]) -> None:
    app.write_resources(RESOURCES)
    window = open_window(app)
    assert window.tab.data is not None
    dialog = ResourcePriceDialog(window.tab.data, [app.id("Couro"), app.id("Lã")], game_language="pt")
    dialog.show()
    qt.processEvents()
    couro, la = dialog.fields
    assert la.edit.placeholderText() == "current: 50\u00a0₭"

    type_price(qt, couro, "1,200")  # Enter: saved, and Lã's turn

    assert app.resources()["Couro"] == {"price": 1200, "time_updated": ts(0)}
    assert la.edit.hasFocus() and copied == ["Couro", "Lã"]
    type_price(qt, la, "abc")
    assert la.status.text() == "invalid, not saved" and dialog.error.text().startswith("Invalid price for [Lã]:")
    assert dialog.saved == ["Couro"]


def test_many_resources_scroll_in_the_form(qt: QApplication, app: App) -> None:
    names = [f"Recurso {i:02}" for i in range(60)]
    app.write_resources({name: {} for name in names})
    window = open_window(app)
    assert window.tab.data is not None
    dialog = ResourcePriceDialog(window.tab.data, [app.id(name) for name in names], game_language="pt")
    dialog.show()
    qt.processEvents()
    scroll, prices = dialog._scroll, dialog._prices
    assert len(dialog.fields) == 60
    assert dialog.height() < prices.sizeHint().height()  # not as tall as every price: they scroll
    assert dialog.height() == qt.primaryScreen().availableGeometry().height() * 2 // 3  # as tall as Qt allows
    # as wide as they need: only the height scrolls
    assert scroll.minimumSizeHint().width() >= prices.sizeHint().width()

    dialog.fields[-1].edit.setFocus()  # as Enter or Tab would reach it
    qt.processEvents()

    assert scroll.verticalScrollBar().value() > 0  # scrolled down to it
    dialog.close()


def test_a_short_form_shows_every_price_and_makes_room_for_an_error(qt: QApplication, app: App) -> None:
    app.write_resources(RESOURCES)
    window = open_window(app)
    assert window.tab.data is not None
    dialog = ResourcePriceDialog(window.tab.data, [app.id("Couro"), app.id("Lã")], game_language="pt")
    dialog.show()
    qt.processEvents()
    scroll, prices = dialog._scroll, dialog._prices
    assert scroll.height() >= prices.sizeHint().height()  # nothing to scroll
    shown = dialog.size()

    dialog.fields[1].edit.setFocus()  # another name copied: the line saying so was kept for it
    qt.processEvents()
    assert dialog.copied.isVisible() and dialog.size() == shown

    type_price(qt, dialog.fields[1], "abc")  # an error under the prices: the dialog grows, the prices stay in sight
    assert dialog.error.isVisible() and dialog.height() > shown.height()
    assert scroll.height() >= prices.sizeHint().height()
    dialog.close()


# ---------------------------------------------------------------- the list an update asks for
def _list(qt: QApplication) -> PriceListDialog:
    """A price list dialog for two resources, one with a price and one without; another item is
    named Madeira too, so it is shown with its level."""
    return PriceListDialog(
        "Price",
        "resources",
        [PriceRequest("Ferro", "Ferro", 1500), PriceRequest("Madeira", "Madeira (level 20)", None)],
        game_language="pt",
    )


def test_the_list_shows_each_item_with_its_current_price(qt: QApplication) -> None:
    dialog = _list(qt)
    assert dialog.windowTitle() == "Price — resources"
    form = dialog.findChild(QFormLayout)
    assert form is not None
    labels = [form.labelForField(edit) for edit in dialog.edits]
    assert [label.text() for label in labels if isinstance(label, QLabel)] == ["[Ferro]", "[Madeira (level 20)]"]
    assert [edit.placeholderText() for edit in dialog.edits] == ["current: 1,500\u00a0₭", "current: unknown"]


def test_the_list_answers_in_order_and_empty_keeps_the_price(qt: QApplication) -> None:
    dialog = _list(qt)
    dialog.edits[0].setText("1,600")

    dialog.save.click()

    assert dialog.answers == [1600, None]
    assert dialog.result() == QDialog.DialogCode.Accepted


def test_closing_the_list_keeps_what_was_typed(qt: QApplication) -> None:
    dialog = _list(qt)
    dialog.edits[1].setText("70")
    dialog.reject()  # Esc or the window's button
    assert dialog.answers == [None, 70]


def test_an_invalid_price_keeps_the_list_open(qt: QApplication) -> None:
    dialog = _list(qt)
    dialog.show()
    dialog.edits[1].setText("abc")

    dialog.save.click()

    assert dialog.isVisible() and dialog.answers == [None, None]
    assert dialog.error.text().startswith("Invalid price for [Madeira (level 20)]:")
    dialog.edits[1].setText("")
    dialog.save.click()
    assert not dialog.isVisible()


def test_a_field_copies_its_name_once_per_turn(qt: QApplication, copied: list[str]) -> None:
    dialog = _list(qt)
    focus_in = QFocusEvent(QEvent.Type.FocusIn, Qt.FocusReason.ActiveWindowFocusReason)

    for edit in (dialog.edits[0], dialog.edits[0], dialog.edits[1]):
        QApplication.sendEvent(edit, focus_in)

    assert copied == ["Ferro", "Madeira"]  # the name the market's search knows
    assert dialog.copied.text() == "[Madeira] copied to the clipboard"


def test_enter_goes_to_the_next_price_and_in_the_last_one_saves(qt: QApplication, copied: list[str]) -> None:
    dialog = _list(qt)
    dialog.show()
    dialog.edits[0].setFocus()
    qt.processEvents()

    QTest.keyClicks(dialog.edits[0], "1600")
    QTest.keyClick(dialog.edits[0], Qt.Key.Key_Return)
    qt.processEvents()
    assert dialog.isVisible() and dialog.edits[1].hasFocus()
    QTest.keyClicks(dialog.edits[1], "70")
    QTest.keyClick(dialog.edits[1], Qt.Key.Key_Return)
    qt.processEvents()

    assert not dialog.isVisible() and dialog.result() == QDialog.DialogCode.Accepted
    assert dialog.answers == [1600, 70]


def test_each_price_of_the_list_is_saved_as_it_is_confirmed(qt: QApplication, copied: list[str]) -> None:
    saved: list[tuple[str, int]] = []

    def save(name: str, price: int) -> None:
        saved.append((name, price))

    requests = [PriceRequest(name, name, None, partial(save, name)) for name in ("Ferro", "Madeira")]
    dialog = PriceListDialog("Price", "resources", requests, game_language="pt")
    dialog.show()
    first, second = dialog.edits
    first.setFocus()
    qt.processEvents()

    QTest.keyClicks(first, "1600")
    assert saved == []  # not while it is being typed
    QTest.keyClick(first, Qt.Key.Key_Return)
    assert saved == [("Ferro", 1600)]  # once, though Enter also leaves the field
    assert first.placeholderText() == "current: 1,600\u00a0₭"
    QTest.keyClicks(second, "abc")
    first.setFocus()  # an invalid price is not saved
    first.clear()  # the price saved is now the current one, which an empty field keeps
    second.clear()
    second.setFocus()
    dialog.save.click()

    assert saved == [("Ferro", 1600)]
    assert dialog.answers == [1600, None]


def test_a_price_of_the_list_that_cannot_be_saved_is_said_and_still_answered(qt: QApplication) -> None:
    failing = [True]

    def save(price: int) -> None:
        if failing[0]:
            raise DataFileError(Path("resources.json"), "disk full")

    dialog = PriceListDialog("Price", "resources", [PriceRequest("Ferro", "Ferro", None, save)], game_language="pt")
    dialog.show()
    dialog.edits[0].setText("70")
    dialog.edits[0].editingFinished.emit()

    assert dialog.error.text().startswith("The price of [Ferro] could not be saved.")
    assert "disk full" in dialog.error.text()
    failing[0] = False
    dialog.edits[0].editingFinished.emit()  # confirmed again: tried again
    assert dialog.error.isHidden()
    dialog.save.click()
    assert dialog.answers == [70]


def test_a_long_list_scrolls(qt: QApplication, copied: list[str]) -> None:
    requests = [PriceRequest(f"Recurso {i:02}", f"Recurso {i:02}", None) for i in range(60)]
    dialog = PriceListDialog("Price", "resources", requests, game_language="pt")
    dialog.show()
    qt.processEvents()
    scroll = dialog._scroll
    prices = scroll.widget()
    assert prices is not None
    assert dialog.height() < prices.sizeHint().height()  # not as tall as every price: they scroll
    assert dialog.height() == qt.primaryScreen().availableGeometry().height() * 2 // 3  # as tall as Qt allows
    assert scroll.minimumSizeHint().width() >= prices.sizeHint().width()  # only the height scrolls

    dialog.edits[-1].setFocus()
    qt.processEvents()

    assert scroll.verticalScrollBar().value() > 0  # scrolled down to it
    dialog.close()


def test_a_name_that_cannot_be_copied_is_said(qt: QApplication, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(name: str) -> None:
        raise PyperclipException("no clipboard")

    monkeypatch.setattr(clipboard, "copy", fail)
    dialog = _list(qt)

    QApplication.sendEvent(dialog.edits[0], QFocusEvent(QEvent.Type.FocusIn, Qt.FocusReason.TabFocusReason))

    assert dialog.error.text() == "The name could not be copied to the clipboard: no clipboard"
