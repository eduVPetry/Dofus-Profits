"""A switch: a check box drawn as a track with a knob, for the one choice that sends clicks and keys
to the game (Read prices from the game automatically). It stays a ``QCheckBox``: checked, toggled
and its text work as a check box's do."""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPaintEvent, QPen
from PySide6.QtWidgets import QCheckBox

from . import theme

TRACK_WIDTH, TRACK_HEIGHT = 36, 20
KNOB_MARGIN = 4  # between the knob and the track's edge
TEXT_GAP = 8  # between the track and the text
FOCUS_GAP = 2  # between the track and the focus ring


class Switch(QCheckBox):
    """A check box that looks like a switch: amber when on, as the dragon's eye."""

    def sizeHint(self) -> QSize:
        """The track, the gap and the text, with room for the focus ring."""
        text = self.fontMetrics().size(Qt.TextFlag.TextShowMnemonic, self.text())
        ring = 2 * (FOCUS_GAP + 1)
        return QSize(TRACK_WIDTH + ring + TEXT_GAP + text.width(), max(TRACK_HEIGHT + ring, text.height()))

    def minimumSizeHint(self) -> QSize:
        """As large as it wants: the text is never cut."""
        return self.sizeHint()

    def hitButton(self, pos: QPoint) -> bool:
        """A click anywhere on it, the text included, switches it."""
        return self.rect().contains(pos)

    def paintEvent(self, event: QPaintEvent) -> None:
        """The track, the knob at the side it is switched to, the focus ring, and the text."""
        palette = theme.current()
        on, enabled = self.isChecked(), self.isEnabled()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not enabled:
            painter.setOpacity(0.5)
        inset = FOCUS_GAP + 1
        track = QRectF(inset, (self.height() - TRACK_HEIGHT) / 2, TRACK_WIDTH, TRACK_HEIGHT)
        radius = TRACK_HEIGHT / 2
        if self.hasFocus():
            painter.setPen(QPen(QColor(palette.eye), 1.5))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            ring = track.adjusted(-FOCUS_GAP, -FOCUS_GAP, FOCUS_GAP, FOCUS_GAP)
            painter.drawRoundedRect(ring, radius + FOCUS_GAP, radius + FOCUS_GAP)
        # Off, the track is as pale as the page: its outline says where it is, as a field's does
        painter.setPen(QPen(QColor(palette.eye if on else palette.outline), 1.0))
        painter.setBrush(QColor(palette.eye if on else palette.edge))
        painter.drawRoundedRect(track.adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)
        painter.setPen(Qt.PenStyle.NoPen)
        knob = TRACK_HEIGHT - 2 * KNOB_MARGIN
        x = track.right() - KNOB_MARGIN - knob if on else track.left() + KNOB_MARGIN
        painter.setBrush(QColor(palette.page if on else palette.ink_muted))
        painter.drawEllipse(QRectF(x, track.top() + KNOB_MARGIN, knob, knob))
        painter.setPen(QColor(palette.ink))
        text = self.rect().adjusted(int(track.right()) + TEXT_GAP, 0, 0, 0)
        painter.drawText(text, Qt.AlignmentFlag.AlignVCenter | Qt.TextFlag.TextShowMnemonic, self.text())
        painter.end()
