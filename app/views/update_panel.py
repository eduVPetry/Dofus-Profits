"""The part of the window under the tables: what starts a price update and how it is done, and, while
one runs, how far it is and what stops it; under them, the log, folded away until it says something.

``PriceUpdates`` runs the updates; this panel holds the widgets and shows one of two faces: the
choices, or the progress (``show_running``).

Two switches say how an update is done. Read prices from the game automatically: recent prices are then
kept; typed ones are always asked, so with it off every price can be typed again. Update the ingredients of
ingredients: whether a manufacturable ingredient's own ingredients are updated too, down every recipe
whichever profession's, and whether it costs the cheaper of buying and manufacturing it
(``Profession.recursive``). The second is never saved: at start and whenever the first is switched, it
goes back to on when prices are read, off when typed. The panel does that and says what each switch does
as it is now; the window saves the first and ranks with the second.
"""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable
from datetime import timedelta

from PySide6.QtCore import Qt
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import QHBoxLayout, QPlainTextEdit, QProgressBar, QPushButton, QToolButton, QVBoxLayout, QWidget

from ..controllers.recipes import duration_label
from ..models.i18n import _
from . import icons, theme
from .flow import FlowLayout
from .parts import make_primary, note, with_keys
from .switch import Switch

LOG_LINES = 8  # the log's height, in lines; the rest scrolls


class Pace:
    """How long an update still takes in a market, from the time its last names took: the recent prices
    it keeps take none, so the average of the whole would promise too little."""

    NAMES = 10  # the last names measured
    FIRST_SECONDS = 10  # nothing is said before: too few names to tell

    def __init__(self, now: Callable[[], float] = time.monotonic) -> None:
        self._now = now
        self.restart()

    def restart(self) -> None:
        """Another market, or another update: what was measured no longer counts."""
        self._steps: deque[tuple[int, float]] = deque(maxlen=self.NAMES + 1)
        self._start: float | None = None

    def left(self, count: int, total: int) -> timedelta | None:
        """Name ``count`` of ``total`` begins: the time left, or None while it cannot be told."""
        if self._steps and count <= self._steps[-1][0]:
            self.restart()
        now = self._now()
        if self._start is None:
            self._start = now
        self._steps.append((count, now))
        first, then = self._steps[0]
        if now - self._start < self.FIRST_SECONDS or count == first:
            return None
        return timedelta(seconds=(now - then) / (count - first) * (total - count + 1))


class UpdatePanel(QWidget):
    """The update's buttons, switches, progress and log. Their texts are set by ``retranslate``, but for
    what the window alone knows: what an update covers (the main button's tooltip)."""

    def __init__(self, *, automated: bool) -> None:
        super().__init__()
        self.update_prices = QPushButton()
        make_primary(self.update_prices)  # the window's main action, in amber or ebony
        self.stop = QPushButton()
        self.stop.setEnabled(False)
        self.reading = Switch()  # the one choice that sends clicks and keys to the game
        self.recursive = Switch()  # the ingredients' own ingredients too: on when read, off when typed, unless changed
        for switch in (self.reading, self.recursive):
            switch.setChecked(automated)
        self.how = note()  # what Read prices from the game does as it is now: in sight, not only when pointed at
        self.progress = QProgressBar()
        self.step = note()  # what is being read, and how long is left
        self.step.setWordWrap(False)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.log.hide()  # folded away until something is written in it
        self.log_toggle = QToolButton()
        self.log_toggle.setCheckable(True)
        self.log_toggle.setArrowType(Qt.ArrowType.RightArrow)
        self.log_toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self._pace = Pace()
        self._lay_out()
        self.dress()
        self.show_running(False, stoppable=False)
        # Connected before the window's own slots, so run before them: it ranks with both switches as they end up
        self.reading.toggled.connect(self._reading_switched)
        self.recursive.toggled.connect(self._explain_recursive)
        self.log_toggle.toggled.connect(self._fold_log)
        self.log.textChanged.connect(self._reveal_log)

    def _lay_out(self) -> None:
        """The choices and the progress, one of them in sight, with the log's button at their right."""
        self._choices = QWidget()
        choices = FlowLayout()
        for widget in (self.update_prices, self.reading, self.recursive):
            choices.addWidget(widget)
        about = QVBoxLayout(self._choices)
        about.setContentsMargins(0, 0, 0, 0)
        about.setSpacing(theme.TIGHT)
        about.addLayout(choices)
        about.addWidget(self.how)

        self._progress = QWidget()
        bar = QHBoxLayout()
        bar.setSpacing(theme.NEAR)
        bar.addWidget(self.progress, 1)
        bar.addWidget(self.stop)
        running = QVBoxLayout(self._progress)
        running.setContentsMargins(0, 0, 0, 0)
        running.setSpacing(theme.TIGHT)
        running.addLayout(bar)
        running.addWidget(self.step)

        top = QHBoxLayout()
        top.setSpacing(theme.APART)
        top.addWidget(self._choices, 1)
        top.addWidget(self._progress, 1)
        top.addWidget(self.log_toggle, 0, Qt.AlignmentFlag.AlignTop)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(theme.NEAR)
        layout.addLayout(top)
        layout.addWidget(self.log)

    def dress(self) -> None:
        """What follows the theme and the text's size: the icons, the notes' font, the log's height."""
        icons.put(self.update_prices, "update", theme.current().on_action)
        icons.put(self.stop, "stop")
        font = theme.note_font()
        for widget in (self.how, self.step, self.log):
            widget.setFont(font)
        self.log.setFixedHeight(QFontMetrics(font).lineSpacing() * LOG_LINES + 2 * theme.NEAR)
        self.reading.update()
        self.recursive.update()

    def retranslate(self) -> None:
        """The panel's own texts in the interface's language."""
        self.update_prices.setText(_("Update prices…"))
        self.update_prices.setShortcut("Ctrl+R")  # after the text, which takes the keys away
        self.stop.setText(_("Stop"))
        self.reading.setText(_("Read prices from the game automatically"))
        self.recursive.setText(_("Update the ingredients of ingredients"))
        self.progress.setFormat(_("%v of %m"))
        self.progress.setAccessibleName(_("Update prices"))
        self.log.setPlaceholderText(_("The progress of price updates shows here."))
        self.log.setAccessibleName(_("Log"))
        self.log_toggle.setText(_("Log"))
        self.log_toggle.setShortcut("Ctrl+L")
        self.log_toggle.setToolTip(
            with_keys(_("Shows or hides the progress of price updates and the errors"), self.log_toggle)
        )
        self._explain_reading(self.reading.isChecked())
        self._explain_recursive(self.recursive.isChecked())

    def _reading_switched(self, on: bool) -> None:
        """Prices come another way now: the ingredients of ingredients go back to that way's default, on
        when read, off when typed."""
        self._explain_reading(on)
        self.recursive.blockSignals(True)  # a default, not the player's choice: no message
        self.recursive.setChecked(on)
        self.recursive.blockSignals(False)
        self._explain_recursive(on)

    def _explain_reading(self, on: bool) -> None:
        """Say what Read prices from the game does as it is now: a single tooltip read as if the switch
        were off even when it was on."""
        if on:
            tip = _("On: the program opens the market in the game and reads the prices on screen")
        else:
            tip = _("Off: no click or key is sent to the game; you type the prices")
        self.reading.setToolTip(tip)
        self.how.setText(tip)

    def _explain_recursive(self, on: bool) -> None:
        """Say what Update the ingredients of ingredients does as it is now."""
        if on:
            tip = _(
                "On: an ingredient any profession manufactures has its own ingredients' prices updated too, "
                "down every recipe, and costs the cheaper of buying and manufacturing it"
            )
        else:
            tip = _("Off: only the items' own ingredients are updated, and each ingredient costs its price")
        self.recursive.setToolTip(tip)

    def show_running(self, running: bool, *, stoppable: bool) -> None:
        """Show the progress instead of the choices, or the choices again; Stop only when the update
        can be stopped."""
        self._choices.setVisible(not running)
        self._progress.setVisible(running)
        self.stop.setEnabled(running and stoppable)
        self.stop.setVisible(stoppable)
        self.progress.setVisible(running)
        self.progress.reset()
        self.step.clear()
        self._pace.restart()

    def show_busy(self, text: str) -> None:
        """Something is under way that nobody can count."""
        self.progress.setRange(0, 0)
        self.step.setText(text)

    def show_step(self, count: int, total: int, text: str) -> None:
        """How far the update is in this market, what it is at, and about how long is left."""
        self.progress.setRange(0, total)
        self.progress.setValue(count)
        left = self._pace.left(count, total)
        if left is not None:
            text += " · " + _("about {time} left in this market").format(time=duration_label(left))
        self.step.setText(text)

    def _fold_log(self, shown: bool) -> None:
        """Show or fold away the log, the toggle's arrow pointing as it is."""
        self.log.setVisible(shown)
        self.log_toggle.setArrowType(Qt.ArrowType.DownArrow if shown else Qt.ArrowType.RightArrow)

    def _reveal_log(self) -> None:
        """Something was written in the log: show it, so a step or an error is never missed."""
        if self.log.toPlainText():
            self.log_toggle.setChecked(True)
