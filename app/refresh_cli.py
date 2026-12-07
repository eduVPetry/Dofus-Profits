"""The terminal side of the price refresh (CLI layer): shows its events and asks for prices.

``app/refresh.py`` reports what happens as events and asks for typed prices with a
``PriceRequest`` (Phase 10). This module prints them as the terminal always did:
one line per name, ``[3/12] Preço de venda de [Espada]: 1.500``.
"""

from __future__ import annotations

from .refresh import (
    BlacklistNotice,
    Event,
    ItemStarted,
    PriceKept,
    PriceNotFound,
    PriceRead,
    PriceRequest,
    ReadingSuspicious,
    StepEnded,
)
from .render import format_kamas, format_price
from .ui import get_price_input

SUSPICIOUS_TEXT = "leitura suspeita (preço de um dígito sem confirmação de outro lote)"


def show(event: Event) -> None:
    match event:
        case BlacklistNotice(category):
            print(f"Alguns {category} estão na blacklist e precisam ser atualizados manualmente.")
        case ItemStarted(count, total, label, name):
            # The rest of the line follows: the price, a reason, or what the user types
            print(f"[{count}/{total}] {label} de [{name}]: ", end="", flush=True)
        case PriceKept(_, price):
            print(format_price(price))
        case PriceRead(_, price):
            print(format_kamas(price))
        case ReadingSuspicious():
            print(SUSPICIOUS_TEXT)
        case PriceNotFound(_, note):
            print(f"não encontrado ({note})" if note else "não encontrado")
        case StepEnded():
            print()


def prompt(request: PriceRequest) -> None:
    """Print the question for ``request``. A blacklisted name or manual entry needs none: the
    ``ItemStarted`` line just printed ends where the answer goes."""
    if request.after_failed_read:
        print(
            f"Não foi possível ler o preço de [{request.name}]. Informe-o manualmente "
            f"(vazio mantém o preço atual: {format_price(request.current)}): ",
            end="",
            flush=True,
        )


def ask_price(request: PriceRequest) -> int | None:
    prompt(request)
    return get_price_input(end="")
