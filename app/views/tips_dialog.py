"""Help > Tips: advice for players on choosing what to craft and keeping the profits reliable.
It only reads: nothing is saved."""

from __future__ import annotations

import html

from PySide6.QtCore import Qt
from PySide6.QtGui import QTextDocumentFragment
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QWidget

from ..models.i18n import _
from ..models.ranking import SORTS
from . import theme
from .parts import dialog_layout


def _sort_label(sort_id: str) -> str:
    """A sort's name as the Sort by box shows it, so a tip names it the same way."""
    return next(_(sort.label) for sort in SORTS if sort.id == sort_id)


def tips() -> list[str]:
    """The tips, in the interface's language, in the order they are shown."""
    return [
        _("Prioritize items with an ROI of at least 100%."),
        _(
            "Always check in the game how many sales the item had in the last 30 days: do not craft items "
            "that no longer sell."
        ),
        _(
            "When leveling a manufacturing profession, sort by the lowest {cost_per_xp} or the highest {profit_per_xp}."
        ).format(cost_per_xp=_sort_label("cost_per_xp"), profit_per_xp=_sort_label("profit_per_xp")),
        _("When choosing items to level a smithmagic profession, sort by {min_price_or_cost}.").format(
            min_price_or_cost=_sort_label("min_price_or_cost")
        ),
        _(
            "Freshness thresholds set too high (Settings > Freshness thresholds…) make the profits unreliable: "
            "they are computed from prices that are too old."
        ),
        _(
            "Shortcuts: Ctrl+F searches, Ctrl+R updates the prices, Ctrl+Shift+R updates what is selected, Enter edits "
            "the prices of the selected item, Ctrl+1 to Ctrl+3 change tabs and Ctrl+L shows the log."
        ),
        _("Enjoy a cup of coffee while you wait for your results."),
    ]


class TipsDialog(QDialog):
    """The tips as a bulleted list, which Qt draws (a disc on each tip's first line, the lines after
    it indented), and a Close button. A taller dialog leaves the room below the list."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle(_("Tips"))
        items = "".join(f'<li style="margin-bottom: 8px">{html.escape(tip)}</li>' for tip in tips())
        self.list = QLabel(f'<ul style="margin: 0 0 0 -20px">{items}</ul>')
        self.list.setTextFormat(Qt.TextFormat.RichText)
        self.list.setWordWrap(True)
        self.list.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.button(QDialogButtonBox.StandardButton.Close).setText(_("Close"))
        buttons.rejected.connect(self.reject)
        layout = dialog_layout(self)
        layout.addWidget(self.list)
        layout.addStretch()
        layout.addWidget(buttons)
        self.setMinimumWidth(theme.scaled(560))

    def shown_tips(self) -> list[str]:
        """The tips as the player reads them, without the list's markup."""
        return QTextDocumentFragment.fromHtml(self.list.text()).toPlainText().splitlines()
