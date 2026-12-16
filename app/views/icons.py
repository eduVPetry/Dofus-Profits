"""The window's icons: line drawings (``app/icons``), coloured as the theme's text when they are asked for.

Each file is drawn in one grey (``theme.CHEVRON_COLOUR``), replaced here by the colour wanted, so an icon
is drawn once for both themes. A widget that shows one asks for it again when the theme or the text's
size changes (its ``set_icons``). An icon only goes with a text, a tooltip or an accessible name that
says the same: alone, it says nothing.
"""

from __future__ import annotations

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QSize
from PySide6.QtGui import QGuiApplication, QIcon, QImageReader, QPixmap
from PySide6.QtWidgets import QAbstractButton

from ..models.path_utils import ICONS_DIR
from . import theme


def icon_size() -> int:
    """The side of an icon beside a text, in pixels: it follows the text's size."""
    return theme.scaled(16)


def pixmap(name: str, colour: str, size: int | None = None) -> QPixmap:
    """The icon ``name`` in ``colour``, ``size`` pixels wide (``icon_size`` unless given), as sharp as
    the sharpest screen shows it."""
    side = icon_size() if size is None else size
    ratio = QGuiApplication.primaryScreen().devicePixelRatio()
    drawing = (ICONS_DIR / f"{name}.svg").read_bytes().replace(theme.CHEVRON_COLOUR.encode(), colour.encode())
    buffer = QBuffer()
    buffer.setData(QByteArray(drawing))
    buffer.open(QIODevice.OpenModeFlag.ReadOnly)
    reader = QImageReader(buffer, QByteArray(b"svg"))
    reader.setScaledSize(QSize(round(side * ratio), round(side * ratio)))
    drawn = QPixmap.fromImage(reader.read())
    drawn.setDevicePixelRatio(ratio)
    return drawn


def icon(name: str, colour: str | None = None) -> QIcon:
    """The icon ``name`` for a button or a field: in ``colour``, or the text's; muted while it is off."""
    palette = theme.current()
    found = QIcon(pixmap(name, colour or palette.ink))
    found.addPixmap(pixmap(name, palette.ink_muted), QIcon.Mode.Disabled)
    return found


def put(button: QAbstractButton, name: str, colour: str | None = None) -> None:
    """Show the icon ``name`` on ``button``, at the text's size."""
    button.setIcon(icon(name, colour))
    button.setIconSize(QSize(icon_size(), icon_size()))
