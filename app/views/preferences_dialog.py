"""The window's preferences, how it looks and speaks: the theme, the text's size, the program's
language and the game's. Nothing is saved until Save; the theme is shown as it is chosen, so the
window puts the saved one back on Cancel.
"""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QComboBox, QDialog, QDialogButtonBox, QGridLayout, QLabel, QSpinBox, QVBoxLayout, QWidget

from ..models.config import FONT_SIZE_DEFAULT, FONT_SIZE_MAX, FONT_SIZE_MIN, THEME_DEFAULT, THEMES
from ..models.i18n import _
from ..models.languages import LANGUAGES
from .texts import theme_label

STEP = 10  # what one click of the box's arrows changes, in percent


class PreferencesDialog(QDialog):
    """The theme, the text's size and the two languages. ``theme``, ``font_size``,
    ``interface_language`` and ``game_language`` are what the player chose, read once the dialog is
    accepted. Restore defaults puts back the theme and the size, not the languages: they say who
    plays, not how the window looks."""

    theme_previewed = Signal(str)  # another theme chosen in the box: the window shows it at once

    def __init__(
        self, theme: str, font_size: int, interface_language: str, game_language: str, *, parent: QWidget | None = None
    ):
        super().__init__(parent)
        self.setWindowTitle(_("Preferences"))
        self.theme_box = QComboBox()
        for choice in THEMES:
            self.theme_box.addItem(theme_label(choice), choice)
        self.theme_box.setCurrentIndex(self.theme_box.findData(theme))
        self.theme_box.currentIndexChanged.connect(lambda: self.theme_previewed.emit(self.theme))
        self.size_box = QSpinBox()
        self.size_box.setRange(FONT_SIZE_MIN, FONT_SIZE_MAX)
        self.size_box.setSingleStep(STEP)
        # TRANSLATORS: what follows the number in the font size's box; French puts a space before it
        self.size_box.setSuffix(_("%"))
        self.size_box.setValue(font_size)
        self.interface_language_box = _language_box(interface_language)
        self.interface_language_box.setToolTip(_("The language of the program's texts; the game's does not change"))
        self.game_language_box = _language_box(game_language)
        self.game_language_box.setToolTip(
            _("The language you play in: the item names are downloaded in it. The prices are kept")
        )
        grid = QGridLayout()
        rows = (
            ((_("Theme"), self.theme_box), (_("Font size"), self.size_box)),
            ((_("Program language"), self.interface_language_box), (_("Game language"), self.game_language_box)),
        )
        for row, pairs in enumerate(rows):
            for column, (text, field) in enumerate(pairs):
                label = QLabel(text)
                label.setBuddy(field)
                grid.addWidget(label, row, 2 * column)
                grid.addWidget(field, row, 2 * column + 1)
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save
            | QDialogButtonBox.StandardButton.Cancel
            | QDialogButtonBox.StandardButton.RestoreDefaults
        )
        self.buttons.button(QDialogButtonBox.StandardButton.Save).setText(_("Save"))
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(_("Cancel"))
        restore = self.buttons.button(QDialogButtonBox.StandardButton.RestoreDefaults)
        restore.setText(_("Restore defaults"))
        restore.setToolTip(_("The theme and the font size; the languages stay"))
        restore.clicked.connect(self.restore_defaults)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(grid)
        layout.addWidget(self.buttons)

    def restore_defaults(self) -> None:
        """Put the default theme and text size in the boxes; saved only with Save."""
        self.theme_box.setCurrentIndex(self.theme_box.findData(THEME_DEFAULT))
        self.size_box.setValue(FONT_SIZE_DEFAULT)

    @property
    def theme(self) -> str:
        """The theme chosen: one of ``THEMES``."""
        return str(self.theme_box.currentData())

    @property
    def font_size(self) -> int:
        """The size chosen, in percent."""
        return self.size_box.value()

    @property
    def interface_language(self) -> str:
        """The program's language chosen."""
        return str(self.interface_language_box.currentData())

    @property
    def game_language(self) -> str:
        """The game's language chosen."""
        return str(self.game_language_box.currentData())


def _language_box(chosen: str) -> QComboBox:
    """A box of the languages, each by its own name, with ``chosen`` selected."""
    box = QComboBox()
    for language, name in LANGUAGES.items():
        box.addItem(name, language)
    box.setCurrentIndex(box.findData(chosen))
    return box
