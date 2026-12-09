"""A price update's steps as lines of the window's log, worded as the terminal prints them
(``refresh_cli``). The update (``app/controllers/window_update.py``) posts each step here."""

from __future__ import annotations

from collections.abc import Callable

from ..controllers.refresh import (
    BlacklistNotice,
    Event,
    ItemStarted,
    PriceKept,
    PriceNotFound,
    PriceRead,
    ReadingSuspicious,
    StepEnded,
    TypingNotice,
)
from ..models.dofus_types import market_label
from ..models.i18n import _
from ..models.numbers import format_kamas
from .refresh_cli import SUSPICIOUS_TEXT, item_line
from .render import format_price


class UpdateLog:
    """Each name on one line of the log, as in the terminal: ``[3/12] Preço de venda de [Espada]: 1.500``.
    Runs in the window's thread."""

    def __init__(self, say: Callable[[str], None], progress: Callable[[int, int, str], None]) -> None:
        self._say = say
        self._progress = progress
        self._line = ""  # the start of the log line of the name being handled

    def show(self, event: Event) -> None:
        """Add the line for one event of the reading loop."""
        match event:
            case BlacklistNotice(category):
                self._say(_("Alguns {0} estão na blacklist: seus preços são digitados.").format(market_label(category)))
            case TypingNotice(category):
                self._say(
                    _("Leitura automática de preços desligada: digite os preços dos {market}.").format(
                        market=market_label(category)
                    )
                )
            case ItemStarted(count, total, label, name):
                self._line = f"[{count}/{total}] {item_line(label, name)}: "
                self._progress(count, total, item_line(label, name))
            case PriceKept(_, price):
                self._say(self._line + format_price(price))
            case PriceRead(_, price):
                self._say(self._line + format_kamas(price))
            case ReadingSuspicious():
                self._say(self._line + _(SUSPICIOUS_TEXT))
            case PriceNotFound(_, note):
                self._say(
                    self._line + (_("não encontrado ({reason})").format(reason=note) if note else _("não encontrado"))
                )
            case StepEnded():
                self._line = ""
