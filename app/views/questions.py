"""The questions the window asks: message boxes whose buttons say what they do, and the dialog that
asks a new server's name."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QWidget,
)

from ..models.i18n import _
from . import icons, theme
from .parts import dialog_layout, field_group, make_primary
from .theme import set_tone


def question_box(parent: QWidget, title: str, text: str) -> QMessageBox:
    """A message box asking ``text``: its first paragraph is the question, the others, under it, what
    to know before answering. The caller adds the buttons."""
    box = QMessageBox(parent)
    box.setWindowTitle(title)
    question, _break, rest = text.partition("\n\n")
    box.setText(question)
    box.setInformativeText(rest)
    frame = box.layout()
    if frame is not None:  # as every dialog's (parts.dialog_layout)
        frame.setContentsMargins(theme.MARGIN, theme.MARGIN, theme.MARGIN, theme.MARGIN)
    box.setIconPixmap(icons.pixmap("question", theme.current().eye, theme.scaled(32)))
    return box


def confirm(parent: QWidget, title: str, text: str, yes: str, *, no: str | None = None, safe: bool = True) -> bool:
    """Ask ``text``; True when the button named ``yes`` is clicked. The other is named ``no``, Cancel
    unless given. Enter answers ``yes``, unless it takes something away (``safe`` False)."""
    box = question_box(parent, title, text)
    box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
    accept, refuse = box.button(QMessageBox.StandardButton.Yes), box.button(QMessageBox.StandardButton.No)
    accept.setText(yes)
    refuse.setText(no or _("Cancel"))
    assert isinstance(accept, QPushButton) and isinstance(refuse, QPushButton)
    if safe:
        make_primary(accept)
    box.setDefaultButton(accept if safe else refuse)
    box.setEscapeButton(refuse)
    answer = box.exec()
    box.deleteLater()
    return answer == QMessageBox.StandardButton.Yes


class ServerNameDialog(QDialog):
    """Asks a new server's name (``name``). After a refused one, it opens with it, to be corrected,
    and says why (``problem``)."""

    def __init__(self, typed: str, problem: str | None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(_("Add server"))
        self.edit = QLineEdit(typed)
        self.edit.selectAll()
        self.edit.textChanged.connect(self._typed)
        self.problem = QLabel(problem or "")
        self.problem.setWordWrap(True)
        self.problem.setVisible(bool(problem))
        set_tone(self.problem, "loss")
        set_tone(self.edit, "loss" if problem else None)
        buttons = QDialogButtonBox()
        self.add = buttons.addButton(_("Add"), QDialogButtonBox.ButtonRole.AcceptRole)
        make_primary(self.add)
        buttons.addButton(_("Cancel"), QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = dialog_layout(self)
        layout.addWidget(field_group(QLabel(_("Server name:")), self.edit))
        layout.addWidget(self.problem)
        layout.addWidget(buttons)
        self.add.setEnabled(bool(self.name))

    @property
    def name(self) -> str:
        """The name typed."""
        return self.edit.text().strip()

    def _typed(self) -> None:
        """The name is being changed: what was wrong with the last one no longer counts."""
        self.add.setEnabled(bool(self.name))
        set_tone(self.edit, None)
        self.problem.hide()
