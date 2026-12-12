"""The window's preferences, how it looks: the text's size. Nothing changes until Save."""

from __future__ import annotations

from PySide6.QtWidgets import QDialog, QDialogButtonBox, QFormLayout, QSpinBox, QVBoxLayout, QWidget

from ..models.config import FONT_SIZE_DEFAULT, FONT_SIZE_MAX, FONT_SIZE_MIN
from ..models.i18n import _

STEP = 10  # what one click of the box's arrows changes, in percent


class PreferencesDialog(QDialog):
    """The text's size, in percent. ``font_size`` is what the player chose, read once the dialog is
    accepted."""

    def __init__(self, font_size: int, *, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle(_("Preferences"))
        self.size_box = QSpinBox()
        self.size_box.setRange(FONT_SIZE_MIN, FONT_SIZE_MAX)
        self.size_box.setSingleStep(STEP)
        # TRANSLATORS: what follows the number in the font size's box; French puts a space before it
        self.size_box.setSuffix(_("%"))
        self.size_box.setValue(font_size)
        form = QFormLayout()
        form.addRow(_("Font size"), self.size_box)
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save
            | QDialogButtonBox.StandardButton.Cancel
            | QDialogButtonBox.StandardButton.RestoreDefaults
        )
        self.buttons.button(QDialogButtonBox.StandardButton.Save).setText(_("Save"))
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(_("Cancel"))
        restore = self.buttons.button(QDialogButtonBox.StandardButton.RestoreDefaults)
        restore.setText(_("Restore defaults"))
        restore.clicked.connect(lambda: self.size_box.setValue(FONT_SIZE_DEFAULT))
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.buttons)

    @property
    def font_size(self) -> int:
        """The size chosen, in percent."""
        return self.size_box.value()
