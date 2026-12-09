"""A price update's steps as lines of the window's log, worded as the terminal prints them
(``refresh_cli``). The update (``app/controllers/window_update.py``) posts each step here."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QCoreApplication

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
from ..models.pricing import format_kamas
from .refresh_cli import SUSPICIOUS_TEXT
from .render import bracketed, format_price


def tr(text: str) -> str:
    """The update's other lines are in this context too: one place to translate them when other languages come."""
    return QCoreApplication.translate("PriceUpdate", text)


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
                self._say(tr("Alguns {0} estão na blacklist: seus preços são digitados.").format(category))
            case TypingNotice(category):
                self._say(tr("Leitura automática de preços desligada: digite os preços dos {0}.").format(category))
            case ItemStarted(count, total, label, name):
                self._line = f"[{count}/{total}] {label} de {bracketed(name)}: "
                self._progress(count, total, f"{label} de {bracketed(name)}")
            case PriceKept(_, price):
                self._say(self._line + format_price(price))
            case PriceRead(_, price):
                self._say(self._line + format_kamas(price))
            case ReadingSuspicious():
                self._say(self._line + tr(SUSPICIOUS_TEXT))
            case PriceNotFound(_, note):
                found = tr("não encontrado")
                self._say(self._line + (f"{found} ({note})" if note else found))
            case StepEnded():
                self._line = ""
