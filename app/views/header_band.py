"""The band across the top of the window: the program's name, and the server chosen.

It is the hide of the mode's dragon, whose egg names the palette (``theme.py``): in light, the ivory
scales of Dardondakal, shaded in the Ivory Dofus' olive gold; in dark, the ebony ones of Grougalorasalar, with
their violet sheen. Each scale catches the light on its tip. They fade out behind the name and before
the server, so that no text is read across them. The band is the window's one bold mark: everything under it
stays quiet.
"""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPaintEvent, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QWidget

from . import theme

SCALE = 24.0  # a scale's width, in pixels
FADE = 180  # the length over which the scales fade, at each end


class HeaderBand(QWidget):
    """The name on the left, then ``choices`` (the window's server widgets) on the right."""

    def __init__(self, choices: Sequence[QWidget | int]) -> None:
        """``choices`` in order; an int is a space of that many pixels between two groups."""
        super().__init__()
        self.setObjectName("band")  # the stylesheet's #band rules
        self.wordmark = QLabel("Dofus Profits")
        self.wordmark.setObjectName("wordmark")
        self._first = next((choice for choice in choices if isinstance(choice, QWidget)), None)
        self.set_fonts()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(theme.MARGIN, theme.NEAR, theme.MARGIN, theme.NEAR)
        layout.setSpacing(theme.NEAR)
        layout.addWidget(self.wordmark)
        layout.addStretch()
        for choice in choices:
            if isinstance(choice, int):
                layout.addSpacing(choice)
            else:
                layout.addWidget(choice)

    def set_fonts(self) -> None:
        """The name's font, at the text's size: at start, and when the size is changed."""
        self.wordmark.setFont(theme.title_font(theme.WORDMARK_PT, 640))

    def paintEvent(self, event: QPaintEvent) -> None:
        """The band, its scales, the fade that keeps the name clear, and the line under it."""
        palette = theme.current()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect())
        band = QColor(palette.band)
        painter.fillRect(rect, band)
        painter.setPen(QPen(QColor(palette.band_scale), 1.0))
        for scale in scales(rect.width(), rect.height(), SCALE):
            # Dark where it comes from under the row above, light at its tip
            box = scale.boundingRect()
            relief = QLinearGradient(box.topLeft(), box.bottomLeft())
            relief.setColorAt(0.0, band)
            relief.setColorAt(1.0, QColor(palette.band_glint))
            painter.setBrush(relief)
            painter.drawPath(scale)  # in order: each covers the scales above it
        # The scales fade in after the name, and out before the choices
        self._fade(painter, self.wordmark.geometry().right(), FADE)
        if self._first is not None:
            self._fade(painter, self._first.geometry().left() - theme.NEAR, -FADE)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(palette.edge))
        painter.drawRect(QRectF(0, rect.height() - 1, rect.width(), 1))
        painter.end()

    def _fade(self, painter: QPainter, start: int, length: int) -> None:
        """Cover the scales up to ``start``, then let them show over ``length`` pixels; a negative
        length goes left, and covers what is right of ``start``."""
        colour = theme.current().band
        fade = QLinearGradient(QPointF(start, 0), QPointF(start + length, 0))
        fade.setColorAt(0.0, QColor(colour))
        fade.setColorAt(1.0, _faded(colour, 0.0))
        end = start + length
        covered = QRectF(0, 0, end, self.height()) if length > 0 else QRectF(end, 0, self.width() - end, self.height())
        painter.fillRect(covered, fade)


def scales(width: float, height: float, size: float) -> list[QPainterPath]:
    """Overlapping scales covering ``width`` × ``height``, in the order to draw them: rows half a
    scale apart, every other row shifted by half a scale, each scale a half disc pointing down. Each
    row covers the lower part of the one above, as scales lie on a dragon."""
    radius = size / 2
    found: list[QPainterPath] = []
    row, y = 0, -radius
    while y < height + radius:
        x = -radius if row % 2 else 0.0
        while x < width + size:
            scale = QPainterPath()
            scale.moveTo(x - radius, y)
            scale.arcTo(QRectF(x - radius, y - radius, size, size), 180, 180)
            scale.closeSubpath()
            found.append(scale)
            x += size
        y += radius
        row += 1
    return found


def _faded(colour: str, opacity: float) -> QColor:
    """``colour`` at ``opacity`` (0 to 1)."""
    faded = QColor(colour)
    faded.setAlphaF(opacity)
    return faded
