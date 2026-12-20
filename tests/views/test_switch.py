"""The switch: a check box in all but its looks."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from app.views.switch import Switch
from app.views.theme import IVORY


def test_the_switch_is_a_check_box_that_clicks_anywhere(dressed: QApplication) -> None:
    switch = Switch("Read prices from the game automatically")
    switch.resize(switch.sizeHint())
    switch.show()

    QTest.mouseClick(switch, Qt.MouseButton.LeftButton, pos=QPoint(switch.width() - 4, switch.height() // 2))

    assert switch.isChecked()  # a click on its text switches it too
    assert switch.minimumSizeHint() == switch.sizeHint()
    assert switch.sizeHint().width() > switch.fontMetrics().horizontalAdvance(switch.text())


@pytest.mark.parametrize("on", [False, True])
def test_the_switch_draws_on_and_off_with_its_focus_ring(dressed: QApplication, on: bool) -> None:
    switch = Switch("Read")
    switch.setChecked(on)
    switch.resize(switch.sizeHint())
    switch.show()
    switch.setFocus()
    dressed.processEvents()

    image = switch.grab().toImage()

    beside_knob = 10 if on else 28  # the knob is on the right when on, on the left when off
    track = image.pixelColor(beside_knob, image.height() // 2).name().upper()
    assert track == (IVORY.eye if on else IVORY.edge)
    switch.setEnabled(False)
    assert not switch.grab().toImage().isNull()  # drawn faded, still drawn
