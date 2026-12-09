"""What a market price panel says, from the text read in its rows (TST-05, BL-06).

Pure functions: the screen and OCR side lives in ``app/services/market_screen.py`` and
``app/services/auto.py``. A reading ends in one of three explicit outcomes, so a failure
is never confused with a price (Q-01):

* ``PRICE``: a price to store;
* ``NOT_FOUND``: nothing usable was read (an OCR failure: never stored);
* ``SUSPICIOUS``: something was read, but it cannot be trusted (D-5, D-11): not
  stored, not offered for manual entry, and the item becomes incomplete.

Resources and consumables are sold in lots of 1, 10, 100 and 1000. The price is
the cheapest unit price across the lots (Q-02). A unit price below 10 is accepted
only when another lot's unit price is also below 10 (D-11 a): OCR sometimes
loses digits, and one reading alone cannot tell a real 7 from a misread 7.000.
Equipment is sold one at a time; a single-digit price is an OCR failure (D-11 c).

Before any price is used, the item window's title must be the name that was
searched for (owner decision): the market's first result can be another item
("Astuto" also finds "Astuto maior"). A title that differs or cannot be read
makes the reading ``NOT_FOUND``: nothing is stored and the old price stays.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum

LOT_SIZES = (1, 10, 100, 1000)
SINGLE_DIGIT_LIMIT = 10  # unit prices below this need a second lot to back them up

# Thousands are grouped with dots ("17.500"). OCR may see a dot as a comma, and
# may add spaces; it may also drop the dots ("17500"), which is still unambiguous.
_GROUPED = re.compile(r"\d{1,3}(?:\.\d{3})+")
_PLAIN = re.compile(r"\d+")


def parse_amount(text: str) -> int | None:
    """'17.500' -> 17500. None unless the text is one well-formed positive number.

    A malformed group ("17.50", "1.7.500") is rejected rather than guessed: a
    wrong price is worse than no price.
    """
    compact = re.sub(r"\s+", "", text).replace(",", ".")
    if not (_GROUPED.fullmatch(compact) or _PLAIN.fullmatch(compact)):
        return None
    value = int(compact.replace(".", ""))
    return value if value > 0 else None


@dataclass(frozen=True)
class Lot:
    size: int  # 1, 10, 100 or 1000
    total: int  # price of the whole lot

    @property
    def unit_price(self) -> float:
        return self.total / self.size


def parse_lot(size_text: str, price_text: str) -> Lot | None:
    """One row of a resource/consumable panel; None if either cell is unreadable."""
    size = parse_amount(size_text)
    total = parse_amount(price_text)
    if size not in LOT_SIZES or total is None:
        return None
    return Lot(size, total)


class Outcome(Enum):
    PRICE = "price"
    NOT_FOUND = "not_found"
    SUSPICIOUS = "suspicious"


@dataclass(frozen=True)
class Reading:
    outcome: Outcome
    price: int | None = None  # set only for Outcome.PRICE
    note: str | None = None  # why nothing was read, for the user (e.g. which item opened)

    def __post_init__(self) -> None:
        if (self.outcome is Outcome.PRICE) != (self.price is not None and self.price > 0):
            raise ValueError(f"inconsistent reading: {self.outcome} with price {self.price!r}")


NOT_FOUND = Reading(Outcome.NOT_FOUND)
SUSPICIOUS = Reading(Outcome.SUSPICIOUS)


def price(value: int) -> Reading:
    return Reading(Outcome.PRICE, value)


def lots_reading(lots: Sequence[Lot]) -> Reading:
    """Resources and consumables: cheapest unit price, with the D-5 cross-check.

    Rows that could not be read are left out by the caller (as before), so the
    price comes from the lots that were read.
    """
    if not lots:
        return NOT_FOUND
    low = [lot for lot in lots if lot.unit_price < SINGLE_DIGIT_LIMIT]
    if len(low) == 1:  # a single-digit unit price that no other lot backs up
        return SUSPICIOUS
    cheapest = min(lot.unit_price for lot in lots)
    # A unit price under 1 kama (a large lot sold very cheaply) still costs something
    return price(max(1, round(cheapest)))


def normalize_name(name: str) -> str:
    """Case, accents and punctuation do not count: 'Poção de Cura-Superior' -> 'pocao de cura superior'."""
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    return " ".join(re.sub(r"[^0-9a-z]+", " ", plain.casefold()).split())


def title_matches(searched: str, title: str) -> bool:
    """The opened item is the one searched for. Exact after normalisation: no fuzzy match,
    since names of different items can differ by a single letter or word."""
    expected = normalize_name(searched)
    return bool(expected) and normalize_name(title) == expected


def says_not_for_sale(screen_text: str) -> bool:
    """The item window of an item nobody is selling: "Este item não está à venda no momento"."""
    return "item nao esta a venda" in normalize_name(screen_text)


def wrong_item(title: str) -> Reading:
    shown = " ".join(title.split())
    return Reading(Outcome.NOT_FOUND, note=f'item aberto: "{shown}"' if shown else "título do item ilegível")


def equipment_reading(price_text: str | None) -> Reading:
    """Equipment: the first row is the cheapest offer; a single-digit price is an OCR failure."""
    value = parse_amount(price_text) if price_text is not None else None
    if value is None or value < SINGLE_DIGIT_LIMIT:
        return NOT_FOUND
    return price(value)
