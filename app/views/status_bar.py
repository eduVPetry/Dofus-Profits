"""The window's status bar: what was just done and the table's counts, and, marked as such, what went
wrong."""

from __future__ import annotations

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QPainter, QPaintEvent
from PySide6.QtWidgets import QStatusBar, QStyle, QStyleOption

from . import icons, theme


class StatusBar(QStatusBar):
    """A status bar whose errors have a sign and a colour of their own (``show_error``). Any message
    shown after one, with Qt's ``showMessage``, is an ordinary one again."""

    def __init__(self) -> None:
        super().__init__()
        self._error = ""

    @property
    def shows_error(self) -> bool:
        """True while the message shown is an error."""
        return bool(self._error) and self.currentMessage() == self._error

    def show_error(self, text: str) -> None:
        """Show ``text``, which says what went wrong, until another message comes."""
        self._error = text
        self.showMessage(text)
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        """The message, under the window's contents; an error's after its sign, in the colour of errors."""
        painter = QPainter(self)
        option = QStyleOption()
        option.initFrom(self)
        self.style().drawPrimitive(QStyle.PrimitiveElement.PE_PanelStatusBar, option, painter, self)
        palette = theme.current()
        colour, left = palette.ink_muted, theme.MARGIN
        if self.shows_error:
            colour, side = palette.loss, icons.icon_size()
            painter.drawPixmap(left, (self.height() - side) // 2, icons.pixmap("alert", colour))
            left += side + theme.NEAR
        place = QRect(left, 0, self.width() - left - theme.MARGIN, self.height())
        painter.setPen(QColor(colour))
        text = self.fontMetrics().elidedText(self.currentMessage(), Qt.TextElideMode.ElideRight, place.width())
        painter.drawText(place, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)
        painter.end()
