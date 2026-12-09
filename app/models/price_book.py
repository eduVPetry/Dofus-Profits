"""Write-through price store for one JSON file (items or resources).

Every price is saved as soon as it is set, so an interrupted batch keeps
everything read before the interruption. An unknown price is never written, and
an existing valid price is never replaced by an unknown one: a failed reading
must not erase a price that was right.

Each change reads the file again and changes only its own entry, so a price saved
meanwhile by another program (the window and the terminal open at the same time)
is kept instead of being overwritten with the copy loaded earlier. A file that
became unreadable meanwhile raises ``DataFileError`` and is not written. The copy
in memory follows the file only after a successful write: a failed write leaves
both as they were. Two writes in the same instant can still lose one of them.

Existing files keep their format: name-keyed records with ``sell_price`` (items)
or ``price`` (resources) and ``time_updated``. Fields that older versions
stored (``craft_cost``, ``profit``, ``roi``) are left as they are and ignored:
those values are always computed from current prices, so they can never be stale.

A suspicious market reading (a single-digit price no other lot backs up) is recorded as ``suspicious_reading`` (its
time). While it is there the stored price is kept in the file but not used: the
item is incomplete. The next price set for the name removes it.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Final

from . import clock
from .dofus_types import ItemEntry, ResourceEntry
from .io_utils import load_items, load_resources, save_data
from .names import name_order
from .pricing import is_fresh, known_price, parse_timestamp

SUSPICIOUS_FIELD: Final = "suspicious_reading"


def _write_sell_price(entry: ItemEntry, price: int) -> None:
    """Where an item's price goes in its record."""
    entry["sell_price"] = price


def _write_buy_price(entry: ResourceEntry, price: int) -> None:
    """Where a resource's price goes in its record."""
    entry["price"] = price


class PriceBook[E: (ItemEntry, ResourceEntry)]:
    """The records of one file, typed as ``dofus_types`` says (the loaders checked them). Only the
    name of the price field differs: ``write_price`` sets it, as a TypedDict takes no key held in
    a variable."""

    def __init__(
        self, path: Path, field: str, load: Callable[[Path], Mapping[str, E]], write_price: Callable[[E, int], None]
    ) -> None:
        self._path = path
        self._field = field
        self._load: Callable[[Path], Mapping[str, E]] = load
        self._write_price: Callable[[E, int], None] = write_price
        self._entries: dict[str, E] = dict(load(path))

    @staticmethod
    def items(path: Path) -> PriceBook[ItemEntry]:
        """The book of a profession's item sell prices."""
        return PriceBook(path, "sell_price", load_items, _write_sell_price)

    @staticmethod
    def resources(path: Path) -> PriceBook[ResourceEntry]:
        """The book of a server's resource buy prices."""
        return PriceBook(path, "price", load_resources, _write_buy_price)

    def names(self) -> list[str]:
        """Every name with a record, in the file's order."""
        return list(self._entries)

    def listing(self, *, by_price: bool, reverse: bool = False) -> list[str]:
        """The names in the resource price list's order: alphabetical (``name_order``: case and
        accents do not count), or by price, cheapest first. Unknown prices cannot be ordered by
        price: they come last. Ties keep the file order. ``reverse``
        (the window's header clicked again): from Z, or the dearest first; unknown prices still last."""
        if not by_price:
            return sorted(self.names(), key=name_order, reverse=reverse)
        known = [name for name in self.names() if self.price(name) is not None]
        unknown = [name for name in self.names() if self.price(name) is None]
        return sorted(known, key=lambda name: self.price(name) or 0, reverse=reverse) + unknown

    def price(self, name: str) -> int | None:
        """The stored price, or None when unknown or set aside by a suspicious reading."""
        entry = self._entries.get(name)
        if entry is None or SUSPICIOUS_FIELD in entry:
            return None
        return known_price(entry.get(self._field))

    def is_suspicious(self, name: str) -> bool:
        """True while the last reading of ``name`` was suspicious."""
        entry = self._entries.get(name)
        return entry is not None and SUSPICIOUS_FIELD in entry

    def is_fresh(self, name: str, threshold_hours: int) -> bool:
        """A price is fresh only if it is known and was observed recently."""
        if self.price(name) is None:
            return False
        return is_fresh(parse_timestamp(self._entries[name].get("time_updated")), threshold_hours, clock.now())

    def set_price(self, name: str, price: int) -> None:
        """Store a known price and its time, saved at once; it clears a suspicious mark.
        Anything but a positive whole number raises ValueError.
        """
        if known_price(price) is None:
            raise ValueError(f"not a valid price for {name!r}: {price!r}")

        def change(entries: dict[str, E]) -> bool:
            entry = entries.setdefault(name, {})
            self._write_price(entry, price)
            entry["time_updated"] = clock.now().isoformat()
            entry.pop(SUSPICIOUS_FIELD, None)
            return True

        self._update(change)

    def mark_suspicious(self, name: str) -> None:
        """A suspicious reading makes the item incomplete; the old price stays in the file, unused:
        a lot that cannot be read reliably may be missing from the market, so the item may not be
        buyable and craftable now, and a calculation with the old price would not be useful."""

        def change(entries: dict[str, E]) -> bool:
            entries.setdefault(name, {})[SUSPICIOUS_FIELD] = clock.now().isoformat()
            return True

        self._update(change)

    def ensure_record(self, name: str) -> None:
        """Create an empty record so the item stays listed while its price is unknown."""

        def change(entries: dict[str, E]) -> bool:
            if name in entries:
                return False
            entries[name] = {}
            return True

        self._update(change)

    def _update(self, change: Callable[[dict[str, E]], bool]) -> None:
        """Read the file again, apply ``change`` to what it holds now and save it if ``change``
        changed something. Memory takes the file's content only once it is saved."""
        entries = dict(self._load(self._path))  # DataFileError: the file is not written
        if change(entries):
            save_data(entries, self._path)
        self._entries = entries


# Code that takes either book: the price steps and the window's dialogs
type AnyPriceBook = PriceBook[ItemEntry] | PriceBook[ResourceEntry]
