"""The band across the top of the window: the program's name, and the server and languages chosen.

It is ebony in both modes, the Ebony Dofus set on the page, with faint overlapping scales, the
black dragon's, drawn across it. They fade out behind the name. The band is the window's one bold
mark: everything under it stays quiet (``theme.py``).
"""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPaintEvent, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QWidget

from . import theme

SCALE = 22.0  # a scale's width, in pixels
SCALE_OPACITY = 0.22  # of the scales' lines, which the band's colour then fades on the left


class HeaderBand(QWidget):
    """The name on the left, then ``choices`` (the window's server and language widgets) on the right."""

    def __init__(self, choices: Sequence[QWidget | int]) -> None:
        """``choices`` in order; an int is a space of that many pixels between two groups."""
        super().__init__()
        self.setObjectName("band")  # the stylesheet's #band rules
        self.wordmark = QLabel("Dofus Profits")
        self.wordmark.setObjectName("wordmark")
        self.set_fonts()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(18, 10, 14, 10)
        layout.setSpacing(6)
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
        """The band's ebony, its scales, and the fade that keeps the name clear."""
        palette = theme.current()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect())
        band = QColor(palette.band)
        painter.fillRect(rect, band)
        painter.setPen(QPen(_faded(palette.band_scale, SCALE_OPACITY), 1.0))
        painter.setBrush(band)
        for scale in scales(rect.width(), rect.height(), SCALE):
            painter.drawPath(scale)  # in order: each covers the scales above it
        # The scales fade in from the left, behind the name
        fade = QLinearGradient(QPointF(0, 0), QPointF(rect.width() * 0.55, 0))
        fade.setColorAt(0.0, band)
        fade.setColorAt(0.45, band)
        fade.setColorAt(1.0, _faded(palette.band, 0.0))
        painter.fillRect(rect, fade)
        painter.end()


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
