"""A price update's steps as lines of the window's log. The update
(``app/controllers/window_update.py``) posts each step here."""

from __future__ import annotations

from collections.abc import Callable

from ..controllers.refresh import (
    Event,
    ItemStarted,
    PriceKept,
    PriceNotFound,
    PriceRead,
    ReadingSuspicious,
    SharedNamesNotice,
    TypingNotice,
)
from ..models.dofus_types import market_label
from ..models.i18n import _
from ..models.numbers import format_kamas
from .texts import SUSPICIOUS_TEXT, format_price, item_line


class UpdateLog:
    """Each name on one line of the log: ``[3/12] Sell price of [Sword]: 1,500``.
    Runs in the window's thread."""

    def __init__(self, say: Callable[[str], None], progress: Callable[[int, int, str], None]) -> None:
        self._say = say
        self._progress = progress

    def _line(self, started: ItemStarted, outcome: str) -> None:
        """The log line of one name: its place, the price it is and whose, and what came of it."""
        self._say(f"[{started.count}/{started.total}] {item_line(started.label, started.name)}: {outcome}")

    def show(self, event: Event) -> None:
        """Add the line for one event of the reading loop."""
        match event:
            case SharedNamesNotice(category):
                self._say(
                    _("Some names of the {0} market belong to more than one item: their prices are typed.").format(
                        market_label(category)
                    )
                )
            case TypingNotice(category):
                self._say(
                    _("Automatic price reading is off: type the {market} prices.").format(market=market_label(category))
                )
            case ItemStarted(count, total, label, name):
                self._progress(count, total, item_line(label, name))
            case PriceKept(started, price):
                self._line(started, format_price(price))
            case PriceRead(started, price):
                self._line(started, format_kamas(price))
            case ReadingSuspicious(started):
                self._line(started, _(SUSPICIOUS_TEXT))
            case PriceNotFound(started, note):
                self._line(started, _("not found ({reason})").format(reason=note) if note else _("not found"))
