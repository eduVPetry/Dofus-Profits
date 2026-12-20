"""The window's menu bar: Settings, View and Help, and the entry of a newer version.

It holds the entries, their texts and their keys; the window says what each one does, but for the two
only a package has (``package_entries.py``), and when they are locked.
"""

from __future__ import annotations

from datetime import timedelta

from PySide6.QtGui import QAction, QActionGroup, QKeySequence
from PySide6.QtWidgets import QMainWindow

from ..controllers.recipes import duration_label
from ..models.config import THEMES
from ..models.i18n import _
from ..services import desktop_entry
from .settings_dialog import NOTIFICATIONS_TAB, READING_TAB, SALE_TAX_TAB, THRESHOLDS_TAB, XP_SORTS_TAB
from .texts import theme_label


class Menus:
    """The entries of ``window``'s menu bar. Their texts are set by ``retranslate``, but for the one
    that says what the window alone knows (``show_recipes_wait``)."""

    def __init__(self, window: QMainWindow, *, theme: str) -> None:
        """``theme`` is the one ticked in View > Theme."""
        bar = window.menuBar()
        # Settings, apart from the choices made at every use
        self.settings_menu = bar.addMenu("")
        self.thresholds_action = QAction(window)
        self.notifications_action = QAction(window)
        self.sale_tax_action = QAction(window)
        self.xp_sorts_action = QAction(window)
        self.reading_action = QAction(window)
        self.recipes_action = QAction(window)
        # The tab of the settings dialog each entry opens, in the menu's order
        self.settings_tabs = {
            THRESHOLDS_TAB: self.thresholds_action,
            NOTIFICATIONS_TAB: self.notifications_action,
            SALE_TAX_TAB: self.sale_tax_action,
            XP_SORTS_TAB: self.xp_sorts_action,
            READING_TAB: self.reading_action,
        }
        self.settings_menu.addActions(list(self.settings_tabs.values()))
        self.settings_menu.addSeparator()
        self.settings_menu.addAction(self.recipes_action)
        # How the window looks: light (Ivory), dark (Ebony), or as the system is
        self.view_menu = bar.addMenu("")
        self.theme_menu = self.view_menu.addMenu("")
        self.theme_actions: dict[str, QAction] = {}
        themes = QActionGroup(window)  # one chosen at a time
        for choice in THEMES:
            action = QAction(window)
            action.setCheckable(True)
            action.setChecked(choice == theme)
            themes.addAction(action)
            self.theme_menu.addAction(action)
            self.theme_actions[choice] = action
        self.preferences_action = QAction(window)
        # Stays in View on macOS too, which would else move it for its name
        self.preferences_action.setMenuRole(QAction.MenuRole.NoRole)
        # The system's own key for preferences, where it has one (Cmd+, on macOS), and Ctrl+, too:
        # Linux and Windows have none
        keys = QKeySequence.keyBindings(QKeySequence.StandardKey.Preferences)
        comma = QKeySequence("Ctrl+,")  # Qt's Ctrl is Cmd on macOS
        self.preferences_action.setShortcuts(keys if comma in keys else [*keys, comma])
        self.view_menu.addSeparator()
        self.view_menu.addAction(self.preferences_action)
        # Only in the Linux package: the source code has a script for it, and Windows needs none
        self.menu_entry_action = QAction(window)
        self.menu_entry_action.setCheckable(True)
        self.menu_entry_action.setVisible(desktop_entry.packaged_program() is not None)
        self.view_menu.addAction(self.menu_entry_action)
        self.view_menu.aboutToShow.connect(self._tick_menu_entry)
        # Advice for players: it only reads, so it stays open to them during an update
        self.help_menu = bar.addMenu("")
        self.tips_action = QAction(window)
        self.help_menu.addAction(self.tips_action)
        # In the menu bar itself, to be seen without opening a menu; only once there is a newer version
        self._new_version: str | None = None
        self.new_version_action = QAction(window)
        self.new_version_action.setVisible(False)
        bar.addAction(self.new_version_action)

    def retranslate(self) -> None:
        """The entries' texts in the interface's language."""
        self.settings_menu.setTitle(_("&Settings"))
        self.thresholds_action.setText(_("Freshness thresholds…"))
        self.notifications_action.setText(_("Notifications…"))
        self.sale_tax_action.setText(_("Sale tax…"))
        self.xp_sorts_action.setText(_("XP sorts…"))
        self.reading_action.setText(_("Reading from the game…"))
        self.view_menu.setTitle(_("&View"))
        self.theme_menu.setTitle(_("Theme"))
        for choice, action in self.theme_actions.items():
            action.setText(theme_label(choice))
        self.preferences_action.setText(_("Preferences…"))
        self.menu_entry_action.setText(_("Show in the application menu"))
        self.help_menu.setTitle(_("&Help"))
        self.tips_action.setText(_("Tips…"))
        self.show_new_version(self._new_version)

    def lock(self, locked: bool) -> None:
        """Lock the settings and the preferences, or unlock them: the game's language too cannot change
        while the prices are written. The recipe update has its own rule (``show_recipes_wait``)."""
        for action in (*self.settings_tabs.values(), self.preferences_action):
            action.setEnabled(not locked)

    def show_recipes_wait(self, wait: timedelta, *, idle: bool) -> None:
        """The recipe update's entry: off, saying how long is left (``wait``), while the last download
        is recent; off too unless the window is ``idle``."""
        text = _("Update the recipes from the API now")
        if wait:
            text += " " + _("(possible again in {wait})").format(wait=duration_label(wait))
        self.recipes_action.setText(text)
        self.recipes_action.setEnabled(not wait and idle)

    def show_new_version(self, version: str | None) -> None:
        """The entry for the newer version; hidden while none is known."""
        self._new_version = version
        if version is not None:
            self.new_version_action.setText(_("Download version {version}").format(version=version))
        self.new_version_action.setVisible(version is not None)

    def _tick_menu_entry(self) -> None:
        """View > Show in the application menu: ticked while the menu has this program."""
        program = desktop_entry.packaged_program()
        self.menu_entry_action.setChecked(program is not None and desktop_entry.installed(program))
