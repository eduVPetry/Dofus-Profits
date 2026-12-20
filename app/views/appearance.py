"""The theme and the text's size the player chose, put on the application: at once when chosen, for a
moment while Preferences previews a theme, and again when the desktop turns light or dark. The colours,
fonts and sizes themselves are in ``theme.py``."""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication

from ..models.config import Config
from ..models.i18n import _
from . import theme
from .texts import theme_label


class Appearance(QObject):
    """Dresses the application as ``config`` says, and changes what it says. It saves nothing: the
    window does, when ``chosen`` is sent."""

    dressed = Signal()  # the application was dressed again: the window sets what its widgets keep of their own
    chosen = Signal(str)  # a choice to save for the next runs, and what to tell the player once it is

    def __init__(self, config: Config, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._config = config
        self._shown_theme = config.theme  # the one dressed in: another while Preferences previews it
        QGuiApplication.styleHints().colorSchemeChanged.connect(self.follow_system)

    def choose_theme(self, choice: str) -> None:
        """The window light (Ivory), dark (Ebony) or as the system is, at once."""
        if choice == self._config.theme:
            return
        self._config.theme = choice
        self._shown_theme = choice
        self._dress()
        self.chosen.emit(_("Theme: {theme}.").format(theme=theme_label(choice)))

    def choose_font_size(self, font_size: int) -> None:
        """The window's text at ``font_size`` percent, at once."""
        if font_size == self._config.font_size:
            return
        self._config.font_size = font_size
        self._dress()
        # TRANSLATORS: a percentage; French puts a space before the sign
        self.chosen.emit(_("Font size: {size}%.").format(size=font_size))

    def preview_theme(self, choice: str) -> None:
        """Dress in ``choice`` without choosing it, as Preferences' theme box is changed."""
        if choice != self._shown_theme:
            self._shown_theme = choice
            self._dress()

    def follow_system(self) -> None:
        """The desktop turned light or dark: the window follows when its theme is the system's."""
        wanted = theme.chosen_palette(self._shown_theme, theme.system_is_dark())
        if self._shown_theme == "system" and wanted is not theme.current():
            self._dress()

    def _dress(self) -> None:
        """Dress the application in the theme shown and the text size chosen, and say so."""
        app = QApplication.instance()
        if isinstance(app, QApplication):
            theme.apply(app, self._shown_theme, self._config.font_size)
        self.dressed.emit()
