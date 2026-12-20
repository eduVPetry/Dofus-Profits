"""The menu bar: what its menus offer, their keys, and the tips."""

from __future__ import annotations

import pytest
from fakes import App
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import QApplication, QDialog
from window_harness import open_window

from app.views.tips_dialog import TipsDialog, tips
from app.views.window import RankingWindow


def _menu_texts(window: RankingWindow) -> list[str]:
    """The Settings menu's entries, as the player reads them."""
    return [action.text() for action in window.menus.settings_menu.actions() if not action.isSeparator()]


def test_the_settings_menu_offers_its_tabs_and_the_recipe_update(qt: QApplication, app: App) -> None:
    window = open_window(app)

    assert window.menus.settings_menu.title() == "&Settings"
    assert _menu_texts(window) == [
        "Freshness thresholds…",
        "Notifications…",
        "Sale tax…",
        "XP sorts…",
        "Reading from the game…",
        "Update the recipes from the API now",
    ]


def test_ctrl_comma_opens_preferences_and_no_longer_the_thresholds(qt: QApplication, app: App) -> None:
    window = open_window(app)

    assert QKeySequence("Ctrl+,") in window.menus.preferences_action.shortcuts()
    assert window.menus.thresholds_action.shortcuts() == []


def test_help_tips_shows_the_tips_with_the_sorts_named_as_in_sort_by(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = open_window(app)
    shown: list[list[str]] = []

    def show(dialog: TipsDialog) -> QDialog.DialogCode:
        shown.append(dialog.shown_tips())
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(TipsDialog, "exec", show)
    assert (window.menus.help_menu.title(), [a.text() for a in window.menus.help_menu.actions()]) == (
        "&Help",
        ["Tips…"],
    )
    window.menus.tips_action.trigger()

    assert len(shown) == 1 and shown[0] == tips()
    sorts = [window.tab.sort.itemText(i) for i in range(window.tab.sort.count())]
    assert {"Manufacturing cost/XP", "Profit/XP", "min(Price, Manufacturing cost)"} <= set(sorts)
    assert "Manufacturing cost/XP" in shown[0][2] and "Profit/XP" in shown[0][2]
    assert "min(Price, Manufacturing cost)" in shown[0][3]


def test_the_tips_stay_open_while_prices_are_updated(qt: QApplication, app: App) -> None:
    window = open_window(app)

    window._lock(True)
    assert window.menus.tips_action.isEnabled()  # it only reads
    window._lock(False)
