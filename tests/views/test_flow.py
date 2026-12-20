"""The rows of widgets that wrap when the window is too narrow for them."""

from __future__ import annotations

from PySide6.QtCore import QRect, Qt
from PySide6.QtWidgets import QApplication, QWidget

from app.views import theme
from app.views.flow import FlowLayout


def _row(*widths: int) -> tuple[QWidget, FlowLayout, list[QWidget]]:
    """A row of widgets as wide as ``widths``, 20 pixels tall, 10 apart."""
    host = QWidget()
    flow = FlowLayout(10)
    host.setLayout(flow)
    widgets = [QWidget() for _width in widths]
    for widget, width in zip(widgets, widths, strict=True):
        widget.setFixedSize(width, 20)
        flow.addWidget(widget)
    return host, flow, widgets


def test_a_row_wraps_what_does_not_fit(qt: QApplication) -> None:
    host, flow, widgets = _row(100, 100, 100)
    host.show()

    host.resize(400, 100)
    flow.activate()
    assert [(w.x(), w.y()) for w in widgets] == [(0, 0), (110, 0), (220, 0)]

    host.resize(220, 100)
    flow.activate()
    assert [(w.x(), w.y()) for w in widgets] == [(0, 0), (110, 0), (0, 20 + theme.NEAR)]
    assert flow.hasHeightForWidth() and flow.heightForWidth(220) == 40 + theme.NEAR
    assert flow.heightForWidth(400) == 20


def test_a_row_is_as_narrow_as_its_widest_widget_and_skips_the_hidden(qt: QApplication) -> None:
    host, flow, widgets = _row(100, 140, 60)
    host.show()

    assert flow.minimumSize().width() == 140 and flow.sizeHint().width() == 320
    widgets[1].hide()
    assert flow.minimumSize().width() == 100 and flow.sizeHint().width() == 170
    flow.setGeometry(QRect(0, 0, 400, 20))
    assert widgets[2].x() == 110  # no hole where the hidden one was


def test_a_row_gives_back_its_widgets(qt: QApplication) -> None:
    _host, flow, widgets = _row(10, 20)

    taken = flow.takeAt(0)

    assert taken is not None and taken.widget() is widgets[0]
    assert flow.count() == 1 and flow.itemAt(1) is None and flow.takeAt(5) is None
    assert flow.expandingDirections() == Qt.Orientation(0)
