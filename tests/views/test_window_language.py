"""The window in the interface's language: every text changes at once, and none is left untranslated."""

from __future__ import annotations

import re
import time
from pathlib import Path

import pytest
from fakes import CLOSE, OPEN, App, pseudo_language, translate_to
from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QComboBox,
    QLabel,
    QLineEdit,
    QTabWidget,
    QTreeWidget,
    QWidget,
)
from window_harness import choose_interface_language, open_window, resource_tab, starting_window, window_rows

from app.controllers.refresh import PriceRequest
from app.models import i18n
from app.models.config import load_config, saved_interface_language
from app.models.io_utils import DataFileWriteError
from app.views import qt_texts
from app.views import window as window_module
from app.views.preferences_dialog import PreferencesDialog
from app.views.price_dialogs import PriceDialog, PriceListDialog, ResourcePriceDialog
from app.views.ranking_table import LEVEL, NAME
from app.views.settings_dialog import SettingsDialog
from app.views.tips_dialog import TipsDialog
from app.views.window import RankingWindow


# ---------------------------------------------------------------- choosing it
def test_choosing_the_interface_language_changes_every_text_at_once_and_next_time(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    app.write_config()
    window = starting_window(app, lambda: pytest.fail("nothing may be downloaded"))
    window.tab.item_search.setText("a")
    before = window_rows(window)

    choose_interface_language(window, "Português")

    assert (app.config.interface_language, i18n.language()) == ("pt", "pt")
    assert window.tabs.tabText(0) == "Equipamentos"
    assert window.menus.preferences_action.text() == "Preferências…"
    assert (
        window.tab.table.headerItem().text(LEVEL) == "Nível"
        and resource_tab(window).table.headerItem().text(1) == "Nível"
    )
    assert list(window.tab.table.shown())[0] == "Classificação"  # the groups too
    group = window.tab.table.topLevelItem(0)
    assert group is not None and group.text(NAME) == "Classificação (1 de 4)"  # with the search kept
    assert window.tab.profession.currentText() == "Ferreiro"
    assert window.tab.sort.itemText(window.tab.sort.findData("cost_per_xp")) == "Custo de manufatura/XP"
    assert window.tab.edit_prices.text() == "Editar preços…"
    assert window.statusBar().currentMessage() == "Idioma do programa: Português."
    assert QCoreApplication.translate("QPlatformTheme", "&Yes") == "&Sim"  # Qt's own buttons too
    assert window.tab.item_search.text() == "a"  # what the player chose stays
    assert app.config.game_language == "pt"
    assert saved_interface_language() == "pt" and load_config().interface_language == "pt"

    choose_interface_language(window, "English")  # and back

    assert window.tabs.tabText(0) == "Equipment" and window_rows(window) == before
    assert QCoreApplication.translate("QPlatformTheme", "&Yes") == "&Yes"
    assert saved_interface_language() == "en"


def test_a_window_opened_in_another_language_shows_it(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    app.config.interface_language = "en"
    i18n.set_language("en")  # as the window's start does, from state.yaml

    window = open_window(app)

    assert window.tabs.tabText(0) == "Equipment"
    assert resource_tab(window).table.bought_shown()[0][1] == "unknown"


def test_an_interface_language_that_cannot_be_saved_is_still_shown_but_said(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    def full_disk(config: object) -> None:
        raise DataFileWriteError(Path("config/state.yaml"), "disco cheio")

    monkeypatch.setattr(window_module, "save_state", full_disk)
    window = open_window(app)

    choose_interface_language(window, "Español")

    assert i18n.language() == "es"
    assert window.statusBar().currentMessage().startswith("La elección no se guardó para las próximas veces")


def test_a_longer_profession_name_still_fits_after_a_language_change(
    qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    translate_to(monkeypatch, tmp_path / "locale", "fr", {"smith": "forgeron au nom bien plus long"})
    monkeypatch.setattr(window_module, "save_state", lambda config: None)
    window = open_window(app)
    window.show()  # sized to the Portuguese names first
    qt.processEvents()

    choose_interface_language(window, "Français")

    box = window.tab.profession
    assert box.currentText() == "Forgeron au nom bien plus long"
    # The row is laid out again over several passes of the event loop: its group first, then the box
    deadline = time.monotonic() + 5
    while box.width() <= box.fontMetrics().horizontalAdvance(box.currentText()) and time.monotonic() < deadline:
        qt.processEvents()
        time.sleep(0.005)
    assert box.width() > box.fontMetrics().horizontalAdvance(box.currentText())
    window.close()


def test_choosing_the_same_interface_language_changes_nothing(qt: QApplication, app: App) -> None:
    window = open_window(app)
    window.statusBar().showMessage("before")

    choose_interface_language(window, "English")

    assert window.statusBar().currentMessage() == "before"


# ---------------------------------------------------------------- every text
@pytest.mark.parametrize(
    "language, yes", [("pt", "&Sim"), ("en", "&Yes"), ("fr", "&Oui"), ("es", "&Sí"), ("de", "&Ja")]
)
def test_qts_own_buttons_follow_the_interface_language(qt: QApplication, language: str, yes: str) -> None:
    qt_texts.translate_qt(language)

    assert QCoreApplication.translate("QPlatformTheme", "&Yes") == yes
    qt_texts.translate_qt("pt")


def _untranslated_widgets(root: QWidget) -> list[str]:
    """The texts of ``root`` and its widgets (in ``Pseudo``) that were never translated: every
    label, button, tooltip, placeholder, tab, header and list entry. The lists of servers and
    languages hold names, as the program's name on the band, and the price fields hold prices: none is
    translated."""
    # The program's name on the band is a name too
    names: tuple[QWidget, ...] = ()
    if isinstance(root, RankingWindow):
        names = (root.servers.server, root.header.wordmark)
    elif isinstance(root, PreferencesDialog):
        names = (root.interface_language_box, root.game_language_box)
    elif isinstance(root, SettingsDialog):
        names = (root.server, root.abort_key_box)  # an address as placeholder, and the names of keys
    texts: list[str] = [root.windowTitle()] if root.windowTitle() != "Dofus Profits" else []
    for widget in [root, *root.findChildren(QWidget)]:
        if widget in names or widget.objectName().startswith("qt_"):
            continue
        texts.append(widget.toolTip())
        if isinstance(root, TipsDialog) and widget is root.list:
            texts.extend(root.shown_tips())  # a rich-text list: its markup is not read
        elif isinstance(widget, (QLabel, QAbstractButton)):
            texts.append(widget.text())
        if isinstance(widget, QLineEdit):
            texts.append(widget.placeholderText())
        if isinstance(widget, QComboBox):
            texts.extend(widget.itemText(i) for i in range(widget.count()))
        if isinstance(widget, QTabWidget):
            texts.extend(widget.tabText(i) for i in range(widget.count()))
        if isinstance(widget, QTreeWidget):
            header = widget.headerItem()
            texts.extend(header.text(i) for i in range(widget.columnCount()))
            rows = [widget.topLevelItem(i) for i in range(widget.topLevelItemCount())]
            texts.extend(row.text(0) for row in rows if row is not None)
    left = []
    for text in texts:
        bare = re.sub(r"\[[^\]]*\]|[\d\W_]", "", text.replace(OPEN, "").replace(CLOSE, ""))
        if bare and not text.startswith(OPEN):
            left.append(text)
    return left


def test_every_text_of_the_window_is_translated(qt: QApplication, app: App, monkeypatch: pytest.MonkeyPatch) -> None:
    pseudo_language(monkeypatch)  # every translated text marked: what is left was never translated
    window = open_window(app)
    window.show_prices()

    assert _untranslated_widgets(window) == []
    window.menus.settings_menu.aboutToShow.emit()
    menu = [
        window.menus.settings_menu.title(),
        *(a.text() for a in window.menus.settings_menu.actions() if not a.isSeparator()),
    ]
    assert [text for text in menu if not text.startswith(OPEN)] == []
    assert window.statusBar().currentMessage().startswith(OPEN)
    assert window.panel.progress.format().startswith(OPEN)
    assert window.panel.log.placeholderText().startswith(OPEN)
    assert window.tab.data is not None
    dialogs: list[QWidget] = [
        PriceDialog(window.tab.data, app.id("E"), game_language="pt"),
        ResourcePriceDialog(window.tab.data, [app.id("Ferro")], game_language="pt"),
        ResourcePriceDialog(window.tab.data, [app.id("Ferro"), app.id("Ferro")], game_language="pt"),
        PriceListDialog("Price", "equipment", [PriceRequest("A", "A", None)], game_language="pt"),
        SettingsDialog(app.config),
        PreferencesDialog("system", 100, "en", "pt"),
        TipsDialog(),
    ]
    help_menu = [window.menus.help_menu.title(), *(a.text() for a in window.menus.help_menu.actions())]
    assert [text for text in help_menu if not text.startswith(OPEN)] == []
    for dialog in dialogs:
        assert _untranslated_widgets(dialog) == [], dialog
