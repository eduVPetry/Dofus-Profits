"""The status bar: an error is told apart from any other message."""

from __future__ import annotations

from PySide6.QtWidgets import QApplication
from window_harness import colours

from app.views import theme
from app.views.status_bar import StatusBar


def test_an_error_in_the_status_bar_has_a_sign_and_a_colour_until_the_next_message(dressed: QApplication) -> None:
    palette = theme.apply(dressed, "light", 100)
    bar = StatusBar()
    bar.resize(600, 30)

    bar.show_error("The choice was not saved")
    error = bar.shows_error, palette.loss in colours(bar.grab().toImage()), bar.currentMessage()
    bar.showMessage("Ranked: 4")
    ordinary = bar.shows_error, palette.loss in colours(bar.grab().toImage()), bar.currentMessage()

    assert error == (True, True, "The choice was not saved")
    assert ordinary == (False, False, "Ranked: 4")
