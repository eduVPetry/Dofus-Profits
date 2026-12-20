"""Preferences: the theme and the font size, shown at once and next time, and the two languages."""

from __future__ import annotations

from pathlib import Path

import pytest
from fakes import App
from PySide6.QtWidgets import QApplication, QDialog, QDialogButtonBox
from window_harness import open_window

from app.models.config import load_config
from app.models.io_utils import DataFileWriteError
from app.models.path_utils import get_state_path
from app.views import theme
from app.views import window as window_module
from app.views.preferences_dialog import PreferencesDialog
from app.views.ranking_table import NAME, PROFIT
from app.views.window import RankingWindow


def _profit_colour(window: RankingWindow) -> str:
    """The colour of the first ranked item's profit."""
    group = window.tab.table.topLevelItem(0)
    assert group is not None and group.childCount()
    row = group.child(0)
    assert row is not None
    return row.foreground(PROFIT).color().name().upper()


def test_choosing_a_theme_dresses_the_window_at_once_and_next_time(
    dressed: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    app.write_config()
    window = open_window(app)
    assert window.menus.theme_actions["system"].isChecked()
    assert _profit_colour(window) in (theme.IVORY.profit, theme.IVORY.loss)

    window.menus.theme_actions["dark"].trigger()

    assert theme.current() is theme.EBONY and theme.EBONY.page in dressed.styleSheet()
    assert _profit_colour(window) in (theme.EBONY.profit, theme.EBONY.loss)  # the rows coloured again
    assert window.menus.theme_actions["dark"].isChecked() and not window.menus.theme_actions["system"].isChecked()
    assert window.statusBar().currentMessage() == "Theme: Dark."
    assert load_config().theme == "dark"

    window.statusBar().showMessage("before")
    window.appearance.choose_theme("dark")  # the same again: nothing changes

    assert window.statusBar().currentMessage() == "before"


def test_a_theme_that_cannot_be_saved_is_still_shown_but_said(
    dressed: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    def full_disk(config: object) -> None:
        raise DataFileWriteError(Path("config/state.yaml"), "disk full")

    monkeypatch.setattr(window_module, "save_state", full_disk)
    window = open_window(app)

    window.menus.theme_actions["light"].trigger()

    assert theme.current() is theme.IVORY and theme.IVORY.page in dressed.styleSheet()
    assert window.statusBar().currentMessage().startswith("The choice was not saved for next time")


def test_the_window_follows_the_system_while_its_theme_is_the_systems(
    dressed: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = open_window(app)
    dark = [False]
    monkeypatch.setattr(theme, "system_is_dark", lambda: dark[0])

    dark[0] = True
    window.appearance.follow_system()

    assert theme.current() is theme.EBONY
    assert _profit_colour(window) in (theme.EBONY.profit, theme.EBONY.loss)

    app.config.theme = "light"  # chosen by the player: the system no longer counts
    dark[0] = False
    window.appearance.follow_system()
    dark[0] = True
    window.appearance.follow_system()

    assert theme.current() is theme.EBONY  # unchanged: nothing was dressed again


def test_the_font_size_saved_in_preferences_is_shown_at_once_and_next_time(
    dressed: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    app.write_config()
    window = open_window(app)
    search_width = window.tab.item_search.width()

    def save_150(dialog: PreferencesDialog) -> QDialog.DialogCode:
        assert dialog.font_size == 100
        dialog.size_box.setValue(150)
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(PreferencesDialog, "exec", save_150)

    window.menus.preferences_action.trigger()

    large = theme.TEXT_PT * 1.5
    assert window.tab.table.font().pointSizeF() == large
    assert window.header.wordmark.font().pointSizeF() == theme.WORDMARK_PT * 1.5
    assert window.tab.item_search.maximumWidth() > search_width
    group = window.tab.table.topLevelItem(0)
    assert group is not None and group.font(0).pointSizeF() == theme.GROUP_PT * 1.5
    assert window.statusBar().currentMessage() == "Font size: 150%."
    assert load_config().font_size == 150

    window.statusBar().showMessage("before")
    window.appearance.choose_font_size(150)  # the same again: nothing changes

    assert window.statusBar().currentMessage() == "before"


def test_preferences_cancelled_change_nothing(qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch) -> None:
    window = open_window(app)
    monkeypatch.setattr(PreferencesDialog, "exec", lambda dialog: QDialog.DialogCode.Rejected)

    window.menus.preferences_action.trigger()

    assert app.config.font_size == 100


def test_preferences_restore_the_default_size(qt: QApplication) -> None:
    dialog = PreferencesDialog("dark", 130, "fr", "pt")

    dialog.buttons.button(QDialogButtonBox.StandardButton.RestoreDefaults).click()

    assert dialog.font_size == 100 and dialog.theme == "system"
    assert dialog.interface_language == "fr" and dialog.game_language == "pt"  # who plays, not the look


def test_a_font_size_that_cannot_be_saved_is_still_shown_but_said(
    dressed: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    def full_disk(config: object) -> None:
        raise DataFileWriteError(Path("config/state.yaml"), "disk full")

    monkeypatch.setattr(window_module, "save_state", full_disk)
    window = open_window(app)

    window.appearance.choose_font_size(120)

    assert window.tab.table.font().pointSizeF() == theme.TEXT_PT * 1.2
    assert window.statusBar().currentMessage().startswith("The choice was not saved for next time")


def test_the_theme_is_previewed_and_put_back_when_preferences_are_cancelled(
    dressed: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    app.write_config()
    window = open_window(app)
    seen: list[str] = []

    def cancel(dialog: PreferencesDialog) -> QDialog.DialogCode:
        dialog.theme_box.setCurrentIndex(dialog.theme_box.findData("dark"))
        seen.append(theme.current().name)
        window.appearance.follow_system()  # the preview is kept while the dialog is open
        seen.append(theme.current().name)
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(PreferencesDialog, "exec", cancel)

    window.menus.preferences_action.trigger()

    assert seen == ["dark", "dark"] and theme.current() is theme.IVORY
    assert app.config.theme == "system" and window.menus.theme_actions["system"].isChecked()
    assert not get_state_path().exists() or "theme: dark" not in get_state_path().read_text(encoding="utf-8")


def test_preferences_save_the_theme_and_both_languages(
    dressed: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    app.write_config()
    app.name_in("en", {"A": "A in English"})
    window = open_window(app)

    def save(dialog: PreferencesDialog) -> QDialog.DialogCode:
        assert (dialog.theme, dialog.interface_language, dialog.game_language) == ("system", "en", "pt")
        dialog.theme_box.setCurrentIndex(dialog.theme_box.findData("dark"))
        dialog.interface_language_box.setCurrentIndex(dialog.interface_language_box.findData("pt"))
        dialog.game_language_box.setCurrentIndex(dialog.game_language_box.findData("en"))
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(PreferencesDialog, "exec", save)

    window.menus.preferences_action.trigger()

    assert theme.current() is theme.EBONY and window.menus.theme_actions["dark"].isChecked()
    assert window.tabs.tabText(0) == "Equipamentos"
    assert "[A in English]" in [row[0] for rows in _window_rows_translated(window) for row in rows]
    loaded = load_config()
    assert (loaded.theme, loaded.interface_language, loaded.game_language) == ("dark", "pt", "en")


def _window_rows_translated(window: RankingWindow) -> list[list[tuple[str]]]:
    """The names in each group of the tab shown, whatever the language of the values."""
    table = window.tab.table
    groups = [table.topLevelItem(i) for i in range(table.topLevelItemCount())]
    return [
        [(child.text(NAME),) for j in range(group.childCount()) if (child := group.child(j)) is not None]
        for group in groups
        if group is not None
    ]
