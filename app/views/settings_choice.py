"""The settings the player chooses in Settings: asked in the dialog (``settings_dialog.py``), and saved by
the rules of ``app/controllers/settings.py``."""

from __future__ import annotations

from dataclasses import dataclass, fields

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QDialog, QWidget

from ..controllers.settings import SettingRefused, change_settings
from ..models.config import Config, NotificationOptions, NotificationSettings, ReadingOptions, Thresholds
from ..models.i18n import _
from ..models.io_utils import DataFileError
from .parts import destroyed_after
from .settings_dialog import THRESHOLDS_TAB, SettingsDialog, Starter


@dataclass(frozen=True)
class ChosenSettings:
    """What the settings dialog holds, saved together."""

    thresholds: Thresholds
    notifications: NotificationSettings | None
    sale_tax_percent: int
    xp_level_window: int
    notification_options: NotificationOptions
    reading_options: ReadingOptions

    @classmethod
    def of(cls, config: Config) -> ChosenSettings:
        """The settings as ``config`` has them now."""
        return cls(
            config.thresholds,
            config.window_notifications,
            config.sale_tax_percent,
            config.xp_level_window,
            config.notification_options,
            config.reading_options,
        )

    def changed_from(self, before: ChosenSettings) -> frozenset[str]:
        """The names of the settings that are not as they were ``before``."""
        names = (field.name for field in fields(self))
        return frozenset(name for name in names if getattr(self, name) != getattr(before, name))


class SettingsChoice(QObject):
    """Opens Settings over ``window`` and saves what is chosen there for the next runs (state.yaml).
    ``start`` runs the test notification's sending."""

    changed = Signal(object)  # the names of the settings saved that changed: the window ranks with them
    said = Signal(str)  # what was done, for the status bar
    failed = Signal(str)  # what went wrong, for the status bar

    def __init__(self, config: Config, *, start: Starter, window: QWidget) -> None:
        super().__init__(window)
        self._config = config
        self._start = start
        self._window = window

    def open_settings(self, tab: int = THRESHOLDS_TAB) -> None:
        """Settings, opened on ``tab``: all saved together when the dialog is accepted; nothing changes
        when it is cancelled."""
        chosen = self.ask_settings(tab)
        if chosen is None:
            return
        changed = chosen.changed_from(ChosenSettings.of(self._config))
        if not changed:
            return
        try:
            change_settings(
                self._config,
                chosen.thresholds,
                chosen.notifications,
                sale_tax_percent=chosen.sale_tax_percent,
                xp_level_window=chosen.xp_level_window,
                notification_options=chosen.notification_options,
                reading_options=chosen.reading_options,
            )
        except SettingRefused as refused:
            self.failed.emit(str(refused))
            return
        except DataFileError as error:
            self.failed.emit(_("The settings were not saved: {0}").format(error))
            return
        self.changed.emit(changed)
        self.said.emit(_("Settings saved."))  # last: the tables' counts do not hide it

    # ---- the dialog (tests answer it)
    def ask_settings(self, tab: int) -> ChosenSettings | None:
        """Ask the settings in the dialog, opened on ``tab``; None when cancelled."""
        with destroyed_after(SettingsDialog(self._config, tab=tab, start=self._start, parent=self._window)) as dialog:
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return None
            return ChosenSettings(
                dialog.thresholds,
                dialog.notifications,
                dialog.sale_tax_percent,
                dialog.xp_level_window,
                dialog.notification_options,
                dialog.reading_options,
            )
