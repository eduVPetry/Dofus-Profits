"""The icons on the buttons: drawn in one colour, the theme's, at the size of the texts."""

from __future__ import annotations

import re

import pytest
from PySide6.QtGui import QColor, QIcon, QImage
from PySide6.QtWidgets import QApplication, QPushButton
from window_harness import colours

from app.models.path_utils import ICONS_DIR
from app.views import icons, theme
from app.views.theme import EBONY, IVORY


def _drawn_in(image: QImage, colour: str) -> bool:
    """True when ``image``'s most opaque pixel has ``colour``: a thin line has none wholly opaque."""
    pixels = [image.pixelColor(x, y) for x in range(image.width()) for y in range(image.height())]
    found, wanted = max(pixels, key=QColor.alpha), QColor(colour)
    pairs = ((found.red(), wanted.red()), (found.green(), wanted.green()), (found.blue(), wanted.blue()))
    return found.alpha() > 127 and all(abs(a - b) <= 2 for a, b in pairs)


TINTED = sorted(
    path.stem for path in ICONS_DIR.glob("*.svg") if path.stem != "icon" and not path.stem.startswith("check-")
)


@pytest.mark.parametrize("name", TINTED)
def test_every_icon_is_drawn_in_the_colour_asked_and_no_other(qt: QApplication, name: str) -> None:
    drawing = (ICONS_DIR / f"{name}.svg").read_text(encoding="utf-8")
    assert set(re.findall("#[0-9A-Fa-f]{6}", drawing)) == {theme.CHEVRON_COLOUR}

    drawn = icons.pixmap(name, "#AB2C26", 32)

    assert drawn.deviceIndependentSize().width() == 32
    assert colours(drawn.toImage()) == {"#AB2C26"}


def test_icons_follow_the_theme_and_the_texts_size_and_fade_while_off(dressed: QApplication) -> None:
    button = QPushButton("Edit")
    for mode, size, palette in (("light", 100, IVORY), ("dark", 150, EBONY)):
        theme.apply(dressed, mode, size)

        icons.put(button, "stop")

        side = 16 * size // 100
        assert icons.icon_size() == button.iconSize().width() == side
        assert _drawn_in(button.icon().pixmap(side, side).toImage(), palette.ink)
        off = button.icon().pixmap(button.iconSize(), QIcon.Mode.Disabled)
        assert _drawn_in(off.toImage(), palette.ink_muted)
