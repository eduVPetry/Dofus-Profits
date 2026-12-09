"""The terminal side of the price refresh (CLI layer): shows its events and asks for prices.

``app/controllers/refresh.py`` reports what happens as events and asks for typed prices with a
list of ``PriceRequest``. This module prints them in the terminal:
one line per name, ``[3/12] Preço de venda de [Espada]: 1.500``.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence

from ..controllers.refresh import (
    BlacklistNotice,
    Event,
    ItemStarted,
    PriceKept,
    PriceNotFound,
    PriceRead,
    PriceRequest,
    ReadingSuspicious,
    StepEnded,
    TypingNotice,
)
from ..models.dofus_types import market_label
from ..models.i18n import N_, _
from ..models.numbers import format_kamas
from .render import format_price
from .ui import get_price_input

SUSPICIOUS_TEXT = N_("leitura suspeita (preço de um dígito sem confirmação de outro lote)")


def item_line(label: str, name: str) -> str:
    """What a price is and whose, as both interfaces say it: "Preço de venda de [Espada]"."""
    return _("{label} de [{name}]").format(label=label, name=name)


def show(event: Event) -> None:
    """Print the line for one event of the reading loop."""
    match event:
        case BlacklistNotice(category):
            print(
                _("Alguns {market} estão na blacklist e precisam ser atualizados manualmente.").format(
                    market=market_label(category)
                )
            )
        case TypingNotice(category):
            print(
                _("Leitura automática de preços desligada: digite os preços dos {market}.").format(
                    market=market_label(category)
                )
            )
        case ItemStarted(count, total, label, name):
            # The rest of the line follows: the price, a reason, or what the user types
            print(f"[{count}/{total}] " + item_line(label, name) + ": ", end="", flush=True)
        case PriceKept(_, price):
            print(format_price(price))
        case PriceRead(_, price):
            print(format_kamas(price))
        case ReadingSuspicious():
            print(_(SUSPICIOUS_TEXT))
        case PriceNotFound(_, note):
            print(_("não encontrado ({reason})").format(reason=note) if note else _("não encontrado"))
        case StepEnded():
            print()


def ask_prices(
    requests: Sequence[PriceRequest], copy: Callable[[str], None], game_language: str
) -> Iterator[int | None]:
    """One price at a time, each when the service takes it: the ``ItemStarted`` line printed just
    before ends where the answer goes, so there is no question to print. The name goes on the
    clipboard first, for the user's own market search. A price may be typed as the game, in
    ``game_language``, writes it."""
    for request in requests:
        copy(request.name)
        yield get_price_input(game_language, end="")
