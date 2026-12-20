"""The band at the top of the window: its scales, between the name and the choices."""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication, QLabel

from app.views import theme
from app.views.header_band import HeaderBand, scales


def test_scales_cover_the_band_row_by_row() -> None:
    drawn = scales(100, 30, 20)

    tops = [path.boundingRect().top() for path in drawn]
    assert tops == sorted(tops)  # the rows from the top down: each covers the one above
    covered = drawn[0].boundingRect()
    for path in drawn:
        covered = covered.united(path.boundingRect())
    assert covered.left() <= 0 and covered.right() >= 100 and covered.bottom() >= 30


@pytest.mark.parametrize("mode", ["light", "dark"])
def test_the_band_draws_its_scales_between_the_name_and_the_choices(dressed: QApplication, mode: str) -> None:
    palette = theme.apply(dressed, mode, 100)
    band = HeaderBand([QLabel("Server"), 18, QLabel("Language")])
    band.resize(900, 60)

    image = band.grab().toImage()

    def colours(left: int, right: int) -> set[str]:
        return {image.pixelColor(x, y).name().upper() for x in range(left, right) for y in range(3, 12)}

    assert colours(2, band.wordmark.geometry().right()) == {palette.band}  # no scale behind the name
    assert colours(890, 899) == {palette.band}  # nor behind the choices
    assert len(colours(400, 450)) > 5  # shaded scales between them
    assert band.objectName() == "band" and band.wordmark.objectName() == "wordmark"
