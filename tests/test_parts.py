"""The parts the window is built from: icons, rows that wrap, notes, the status bar's errors, the
questions and the update's panel."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")  # no screen needed; set before Qt loads

import re
from collections.abc import Callable, Iterator
from datetime import timedelta

import pytest
from PySide6.QtCore import QRect, Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QImage, QPalette
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QFormLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QWidget

from app.models.path_utils import ICONS_DIR
from app.views import icons, parts, theme
from app.views.flow import FlowLayout
from app.views.questions import ServerNameDialog, confirm
from app.views.status_bar import StatusBar
from app.views.theme import EBONY, IVORY
from app.views.update_panel import Pace, UpdatePanel


@pytest.fixture
def dressed(qt: QApplication, monkeypatch: pytest.MonkeyPatch) -> Iterator[QApplication]:
    """The application undressed again once the test is over, as the other tests know it."""
    monkeypatch.setattr(theme, "_current", IVORY)
    monkeypatch.setattr(theme, "_scale", 1.0)
    font = qt.font()
    yield qt
    qt.setFont(font)
    qt.setStyleSheet("")
    qt.setPalette(QPalette())
    qt.styleHints().setColorScheme(Qt.ColorScheme.Unknown)


def _colours(image: QImage) -> set[str]:
    """The colours of ``image``'s opaque pixels."""
    return {
        image.pixelColor(x, y).name().upper()
        for x in range(image.width())
        for y in range(image.height())
        if image.pixelColor(x, y).alpha() == 255
    }


def _drawn_in(image: QImage, colour: str) -> bool:
    """True when ``image``'s most opaque pixel has ``colour``: a thin line has none wholly opaque."""
    pixels = [image.pixelColor(x, y) for x in range(image.width()) for y in range(image.height())]
    found, wanted = max(pixels, key=QColor.alpha), QColor(colour)
    pairs = ((found.red(), wanted.red()), (found.green(), wanted.green()), (found.blue(), wanted.blue()))
    return found.alpha() > 127 and all(abs(a - b) <= 2 for a, b in pairs)


# ---------------------------------------------------------------- the icons
TINTED = sorted(
    path.stem for path in ICONS_DIR.glob("*.svg") if path.stem != "icon" and not path.stem.startswith("check-")
)


@pytest.mark.parametrize("name", TINTED)
def test_every_icon_is_drawn_in_the_colour_asked_and_no_other(qt: QApplication, name: str) -> None:
    drawing = (ICONS_DIR / f"{name}.svg").read_text(encoding="utf-8")
    assert set(re.findall("#[0-9A-Fa-f]{6}", drawing)) == {theme.CHEVRON_COLOUR}

    drawn = icons.pixmap(name, "#AB2C26", 32)

    assert drawn.deviceIndependentSize().width() == 32
    assert _colours(drawn.toImage()) == {"#AB2C26"}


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


# ---------------------------------------------------------------- the rows that wrap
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


# ---------------------------------------------------------------- forms
def test_labels_name_their_fields_to_a_screen_reader(qt: QApplication) -> None:
    label, field = QLabel("Levels"), QLineEdit()
    group = parts.field_group(label, field, QLabel("to"))
    assert label.buddy() is field and field.parentWidget() is group

    host = QWidget()
    form = parts.form_layout()
    host.setLayout(form)
    explained = QLineEdit()
    parts.add_explained(form, "Language", explained, "Of the program's texts")
    item = form.itemAt(0, QFormLayout.ItemRole.LabelRole)
    assert item is not None
    named = item.widget()
    assert isinstance(named, QLabel) and named.buddy() is explained
    assert "Of the program's texts" in {shown.text() for shown in host.findChildren(QLabel)}


# ---------------------------------------------------------------- the status bar
def test_an_error_in_the_status_bar_has_a_sign_and_a_colour_until_the_next_message(dressed: QApplication) -> None:
    palette = theme.apply(dressed, "light", 100)
    bar = StatusBar()
    bar.resize(600, 30)

    bar.show_error("The choice was not saved")
    error = bar.shows_error, palette.loss in _colours(bar.grab().toImage()), bar.currentMessage()
    bar.showMessage("Ranked: 4")
    ordinary = bar.shows_error, palette.loss in _colours(bar.grab().toImage()), bar.currentMessage()

    assert error == (True, True, "The choice was not saved")
    assert ordinary == (False, False, "Ranked: 4")


# ---------------------------------------------------------------- the questions
def _answer(act: Callable[[QMessageBox], None]) -> None:
    """Act on the message box opened next."""

    def answer() -> None:
        box = QApplication.activeModalWidget()
        assert isinstance(box, QMessageBox)
        act(box)

    QTimer.singleShot(0, answer)


@pytest.mark.parametrize(("safe", "chosen"), [(True, True), (False, False)])
def test_enter_answers_yes_unless_it_takes_something_away(qt: QApplication, safe: bool, chosen: bool) -> None:
    seen: list[tuple[str, str, list[str], object]] = []

    def enter(box: QMessageBox) -> None:
        buttons = [button.text() for button in box.buttons()]
        primary = [button.text() for button in box.buttons() if button.property("role") == "primary"]
        seen.append((box.text(), box.informativeText(), sorted(buttons), primary))
        QTest.keyClick(box, Qt.Key.Key_Return)

    _answer(enter)
    assert confirm(QWidget(), "Server", "Remove it?\n\nIts prices stay.", "Remove", safe=safe) is chosen

    main = ["Remove"] if safe else []
    assert seen == [("Remove it?", "Its prices stay.", ["Cancel", "Remove"], main)]


def test_escape_refuses_and_the_other_button_can_be_named(qt: QApplication) -> None:
    names: list[str] = []

    def escape(box: QMessageBox) -> None:
        names.extend(sorted(button.text() for button in box.buttons()))
        QTest.keyClick(box, Qt.Key.Key_Escape)

    _answer(escape)
    assert confirm(QWidget(), "Prices", "Type them?", "Type them", no="Skip") is False
    assert names == ["Skip", "Type them"]


def test_a_refused_server_name_is_corrected_rather_than_typed_again(qt: QApplication) -> None:
    dialog = ServerNameDialog("a/b", "A name cannot have a /.")
    dialog.show()
    assert dialog.problem.isVisible() and dialog.edit.property("tone") == "loss"
    assert dialog.edit.selectedText() == "a/b"

    QTest.keyClicks(dialog.edit, " Draco ")

    assert dialog.name == "Draco"
    assert dialog.problem.isHidden() and dialog.edit.property("tone") is None
    QTest.keyClick(dialog.edit, Qt.Key.Key_Return)
    assert dialog.result() == QDialog.DialogCode.Accepted


def test_an_empty_server_name_cannot_be_added(qt: QApplication) -> None:
    dialog = ServerNameDialog("", None)
    dialog.show()
    assert dialog.problem.isHidden() and not dialog.add.isEnabled()
    QTest.keyClicks(dialog.edit, "  ")
    assert not dialog.add.isEnabled()
    QTest.keyClicks(dialog.edit, "x")
    assert dialog.add.isEnabled()


# ---------------------------------------------------------------- the update's panel
class _Clock:
    """Seconds that pass when told to."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def test_the_time_left_is_told_after_ten_seconds_from_the_last_names() -> None:
    clock = _Clock()
    pace = Pace(clock)

    assert pace.left(1, 100) is None  # nothing measured
    clock.now = 4
    assert pace.left(2, 100) is None  # too early to tell
    for count in range(3, 21):  # 4 seconds each
        clock.now += 4
        told = pace.left(count, 100)
    assert told == timedelta(seconds=4 * 81)  # the 20th and the 80 after it
    for count in range(21, 32):  # the last ten are faster
        clock.now += 1
        told = pace.left(count, 100)
    assert told == timedelta(seconds=70)


def test_the_time_left_starts_over_in_the_next_market() -> None:
    clock = _Clock()
    pace = Pace(clock)
    for count in range(1, 6):
        pace.left(count, 5)
        clock.now += 10

    assert pace.left(1, 50) is None
    clock.now += 2
    assert pace.left(2, 50) is None


def test_the_panel_shows_the_choices_or_the_progress(qt: QApplication) -> None:
    panel = UpdatePanel(automated=True)
    panel.retranslate()
    panel.show()
    assert panel.reading.isChecked() and panel.recursive.isChecked()
    assert panel.update_prices.isVisible() and not panel.progress.isVisible() and not panel.stop.isEnabled()

    panel.show_running(True, stoppable=True)
    panel.show_step(3, 12, "Price of [Gobball Cape]")

    assert not panel.update_prices.isVisible() and not panel.reading.isVisible()
    assert panel.progress.isVisible() and panel.stop.isVisible() and panel.stop.isEnabled()
    assert (panel.progress.value(), panel.progress.maximum()) == (3, 12)
    assert panel.step.text() == "Price of [Gobball Cape]"

    panel.show_running(False, stoppable=False)
    assert panel.update_prices.isVisible() and panel.step.text() == ""


def test_the_panel_says_how_long_is_left(qt: QApplication) -> None:
    clock = _Clock()
    panel = UpdatePanel(automated=True)
    panel._pace = Pace(clock)
    panel.show_running(True, stoppable=True)
    for count in range(1, 5):
        clock.now += 30
        panel.show_step(count, 13, "Price of [Gobball Cape]")

    assert panel.step.text() == "Price of [Gobball Cape] · about 5 minutes left in this market"


def test_what_cannot_be_stopped_has_no_stop_and_no_count(qt: QApplication) -> None:
    panel = UpdatePanel(automated=False)
    panel.show()
    panel.show_running(True, stoppable=False)
    panel.show_busy("Updating the recipes from the API…")

    assert panel.progress.isVisible() and not panel.stop.isVisible()
    assert panel.progress.maximum() == 0  # moving, without a count
    assert panel.step.text() == "Updating the recipes from the API…"


def test_the_panels_explanation_is_in_sight(qt: QApplication) -> None:
    panel = UpdatePanel(automated=False)
    panel.retranslate()
    off = "Off: no click or key is sent to the game; you type the prices"
    assert panel.how.text() == panel.reading.toolTip() == off

    panel.reading.setChecked(True)
    on = "On: the program opens the market in the game and reads the prices on screen"
    assert panel.how.text() == panel.reading.toolTip() == on


def test_switching_reading_puts_the_other_switch_back_without_a_word(qt: QApplication) -> None:
    panel = UpdatePanel(automated=True)
    panel.retranslate()
    told: list[bool] = []
    seen: list[bool] = []  # the other switch, as whoever hears of the first finds it
    panel.recursive.toggled.connect(told.append)
    panel.reading.toggled.connect(lambda _on: seen.append(panel.recursive.isChecked()))

    panel.reading.setChecked(False)
    assert panel.recursive.toolTip().startswith("Off:")
    panel.reading.setChecked(True)
    assert panel.recursive.toolTip().startswith("On:")
    assert seen == [False, True] and told == []

    panel.recursive.setChecked(False)  # the player's choice is told
    assert told == [False] and panel.reading.isChecked()
    assert panel.recursive.toolTip().startswith("Off:")
