"""The price update's panel: its switches and their explanation, the progress, and the time left."""

from __future__ import annotations

from datetime import timedelta

from PySide6.QtWidgets import QApplication

from app.views.update_panel import Pace, UpdatePanel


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
