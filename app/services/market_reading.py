"""What a market price panel says, from the text read in its rows.

Pure functions: the screen and OCR side lives in ``app/services/market_screen.py`` and
``app/services/auto.py``, so these rules can be tested on recorded text. A reading ends in
one of three explicit outcomes, so a failure is never confused with a price:

* ``PRICE``: a price to store;
* ``NOT_FOUND``: nothing usable was read (an OCR failure: never stored);
* ``SUSPICIOUS``: something was read, but it cannot be trusted: not stored, not
  offered for manual entry, and the item becomes incomplete.

Resources and consumables are sold in lots of 1, 10, 100 and 1000. The price is
the cheapest unit price across the lots, to the nearest kama; as a price to pay it is rounded
up, so manufacturing never looks cheaper than it is. A unit price below 10 is accepted only
when another lot's unit price is also below 10: OCR sometimes loses digits, and one
reading alone cannot tell a real 7 from a misread 7.000. Above that, the cheapest lot is
refused when it is far below the next one, or when a lot size was read twice. Equipment is
sold one at a time, with no other lot to check against; a single-digit price is treated as
an OCR failure.

Last, ``checked_against_saved`` refuses a price far below the one saved before: the only
check for equipment, and for a resource of which one lot was read. Only a fall counts: lost
digits make a price lower, and a rise is how a wrong saved price is corrected by reading again.

Before any price is used, the item window's title must be the name that was
searched for: the market's first result can be another item
("Astuto" also finds "Astuto maior"). A name too long for the window is shown cut, with
an ellipsis: then what is shown must be how the name begins. A title that differs or cannot be read
makes the reading ``NOT_FOUND``: nothing is stored and the old price stays.
"""

from __future__ import annotations

import math
import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from enum import Enum

from ..models.i18n import _
from ..models.names import normalize_name

LOT_SIZES = (1, 10, 100, 1000)
SINGLE_DIGIT_LIMIT = 10  # unit prices below this need a second lot to back them up
# The cheapest lot this many times cheaper than the next one is a misreading. A lot of 10 read as 100
# makes it about 10 times cheaper; the lots of the captured markets differ by less than 3 times
LOT_GAP = 5
SAVED_GAP = 10  # a price this many times below the saved one is a misreading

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
    """One lot on offer: its size and the price of the whole lot."""

    size: int  # 1, 10, 100 or 1000
    total: int  # price of the whole lot

    @property
    def unit_price(self) -> float:
        """The price of one unit in this lot."""
        return self.total / self.size


def parse_lot(size_text: str, price_text: str) -> Lot | None:
    """One row of a resource/consumable panel; None if either cell is unreadable."""
    size = parse_amount(size_text)
    total = parse_amount(price_text)
    if size not in LOT_SIZES or total is None:
        return None
    return Lot(size, total)


class Outcome(Enum):
    """How a reading ended: a price, nothing usable, or a price that cannot be trusted."""

    PRICE = "price"
    NOT_FOUND = "not_found"
    SUSPICIOUS = "suspicious"


@dataclass(frozen=True)
class Reading:
    """The result of reading one item in the market."""

    outcome: Outcome
    price: int | None = None  # set only for Outcome.PRICE
    rounded_up: int | None = None  # the price rounded up, where that differs from ``price``
    note: str | None = None  # why nothing was read, for the user (e.g. which item opened)

    def __post_init__(self) -> None:
        if (self.outcome is Outcome.PRICE) != (self.price is not None and self.price > 0):
            raise ValueError(f"inconsistent reading: {self.outcome} with price {self.price!r}")

    def for_buying(self) -> Reading:
        """This reading as a price to pay: a fraction of a kama is rounded up."""
        return self if self.rounded_up is None else replace(self, price=self.rounded_up, rounded_up=None)


NOT_FOUND = Reading(Outcome.NOT_FOUND)
SUSPICIOUS = Reading(Outcome.SUSPICIOUS)


def price(value: int) -> Reading:
    """A reading that found ``value``."""
    return Reading(Outcome.PRICE, value)


def lots_reading(lots: Sequence[Lot]) -> Reading:
    """Resources and consumables: cheapest unit price, with the lots cross-checked.

    Rows that could not be read are left out by the caller, so the
    price comes from the lots that were read.
    """
    if not lots:
        return NOT_FOUND
    low = [lot for lot in lots if lot.unit_price < SINGLE_DIGIT_LIMIT]
    if len(low) == 1:  # a single-digit unit price that no other lot backs up
        return SUSPICIOUS
    if len({lot.size for lot in lots}) < len(lots):  # the market shows each size once: one was misread
        return SUSPICIOUS
    cheapest, *others = sorted(lot.unit_price for lot in lots)
    # Two single-digit prices already back each other up, and between them a few kamas are a big gap
    if others and others[0] >= SINGLE_DIGIT_LIMIT and cheapest * LOT_GAP <= others[0]:
        return SUSPICIOUS
    # A unit price under 1 kama (a large lot sold very cheaply) still costs something
    nearest, up = max(1, round(cheapest)), math.ceil(cheapest)
    return Reading(Outcome.PRICE, nearest, rounded_up=up if up != nearest else None)


def checked_against_saved(reading: Reading, saved: int | None) -> Reading:
    """``reading``, or ``SUSPICIOUS`` when its price is far below the one ``saved`` before (None: none was)."""
    if reading.price is not None and saved is not None and reading.price * SAVED_GAP <= saved:
        return SUSPICIOUS
    return reading


# A name too long for the item window ends in an ellipsis: "Bateria recarregável do Hiperesc...".
# OCR may read its dots as commas, or lose one of them
ELLIPSIS = re.compile(r"(?:…|[.,]{2,})\s*$")
# Letters, normalised, that must be left before the ellipsis: the game cuts only long names, and a
# few letters would match many items
SHORTENED_MIN = 12


def title_matches(searched: str, title: str) -> bool:
    """The opened item is the one searched for. Exact after normalisation: no fuzzy match,
    since names of different items can differ by a single letter or word. A title the game
    shortened with an ellipsis matches when what it shows is how the name begins.

    A capital I and a small l are the same shape in the game's font, and OCR takes one for the
    other ("Sombreiro de El Piko" reads "Sombreiro de EI Piko"): they count as one letter. No two
    names in the Portuguese item list differ by that alone."""
    return _same_name(searched, title) or _same_name(searched.replace("I", "l"), title.replace("I", "l"))


def _same_name(searched: str, title: str) -> bool:
    """``title_matches``, with every letter as it is."""
    expected = normalize_name(searched)
    if not expected:
        return False
    shown = ELLIPSIS.sub("", title.strip())
    if shown == title.strip():
        return normalize_name(title) == expected
    start = normalize_name(shown)
    return len(start) >= SHORTENED_MIN and len(start) < len(expected) and expected.startswith(start)


# What the item window of an item nobody sells says, by game language, normalised: a part only, so
# a line break or a misread word around it does not count. As the game words it (a guess would turn
# every unsold item into a wrong reading):
# "Este item não está à venda no momento", "This item is not currently for sale",
# "Cet objet n'est pas en vente actuellement" ("n'est" may read as "nest"),
# "Este objeto no está actualmente en venta", "Dieser Gegenstand steht derzeit nicht zum Verkauf"
NOT_FOR_SALE_TEXTS = {
    "pt": "item nao esta a venda",
    "en": "item is not currently for sale",
    "fr": "est pas en vente",
    "es": "objeto no esta actualmente en venta",
    "de": "steht derzeit nicht zum verkauf",
}


def says_not_for_sale(screen_text: str, language: str) -> bool:
    """The item window of an item nobody is selling, in the game's ``language``."""
    return NOT_FOR_SALE_TEXTS[language] in normalize_name(screen_text)


def wrong_item(title: str) -> Reading:
    """A reading refused because the item window opened is not the one searched for."""
    shown = " ".join(title.split())
    return Reading(
        Outcome.NOT_FOUND,
        note=_('item opened: "{title}"').format(title=shown) if shown else _("item title unreadable"),
    )


def equipment_reading(price_text: str | None) -> Reading:
    """Equipment: the first row is the cheapest offer; a single-digit price is an OCR failure."""
    value = parse_amount(price_text) if price_text is not None else None
    if value is None or value < SINGLE_DIGIT_LIMIT:
        return NOT_FOUND
    return price(value)
