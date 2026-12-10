"""Write-through price store for one JSON file (items or resources), keyed by the game's item id.

Every price is saved as soon as it is set, so an interrupted batch keeps
everything read before the interruption. An unknown price is never written, and
an existing valid price is never replaced by an unknown one: a failed reading
must not erase a price that was right.

Each change reads the file again and changes only its own entry, so a price saved
meanwhile by another program (two windows open at the same time)
is kept instead of being overwritten with the copy loaded earlier. A file that
became unreadable meanwhile raises ``DataFileError`` and is not written. The copy
in memory follows the file only after a successful write: a failed write leaves
both as they were. Two writes in the same instant can still lose one of them.

Records are keyed by the item's id (written as text, in id order), with ``sell_price``
(items) or ``price`` (resources) and ``time_updated``. An id, unlike a name, is never
shared by two items and stays the same in every language of the game. Craft cost, profit
and ROI are never stored: they are always computed from current prices, so they can never be stale.

A suspicious market reading (a price too low or inconsistent to trust) is recorded as ``suspicious_reading`` (its
time). While it is there the stored price is kept in the file but not used: the
item is incomplete. The next price set for the item removes it.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from datetime import datetime
from pathlib import Path
from typing import Final

from . import clock
from .dofus_types import ItemEntry, ItemId, ResourceEntry
from .game_items import ItemOrder
from .io_utils import load_item_prices, load_resource_prices, save_by_id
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
        self,
        path: Path,
        field: str,
        load: Callable[[Path], Mapping[ItemId, E]],
        write_price: Callable[[E, int], None],
    ) -> None:
        self._path = path
        self._field = field
        self._load: Callable[[Path], Mapping[ItemId, E]] = load
        self._write_price: Callable[[E, int], None] = write_price
        self._entries: dict[ItemId, E] = dict(sorted(load(path).items()))

    @staticmethod
    def items(path: Path) -> PriceBook[ItemEntry]:
        """The book of a profession's item sell prices."""
        return PriceBook(path, "sell_price", load_item_prices, _write_sell_price)

    @staticmethod
    def resources(path: Path) -> PriceBook[ResourceEntry]:
        """The book of a server's resource buy prices."""
        return PriceBook(path, "price", load_resource_prices, _write_buy_price)

    @property
    def holds_buy_prices(self) -> bool:
        """True for the resources' book, whose prices are paid; False for the items', which are earned."""
        return self._field == "price"

    def ids(self) -> list[ItemId]:
        """Every item with a record, in id order."""
        return list(self._entries)

    def listing(
        self,
        order: Callable[[ItemId], ItemOrder],
        *,
        by_price: bool,
        reverse: bool = False,
        also: Iterable[ItemId] = (),
    ) -> list[ItemId]:
        """The items in the resource price list's order: alphabetically, as ``order`` places them
        (``GameItems.order``: by name, case and accents aside, then level), or by price, cheapest
        first, ties alphabetically. Unknown prices cannot be ordered by price: they come last,
        alphabetically. ``reverse`` (the window's header clicked again): from Z, or the dearest
        first; unknown prices still last. ``also`` lists items without a record too, once each
        (the window's Every resource): their price is unknown."""
        alphabetical = sorted(set(self.ids()).union(also), key=order)
        if not by_price:
            return alphabetical[::-1] if reverse else alphabetical
        known = [item_id for item_id in alphabetical if self.price(item_id) is not None]
        unknown = [item_id for item_id in alphabetical if self.price(item_id) is None]
        # sorted() is stable, also with reverse=True: equal prices keep the alphabetical order
        return sorted(known, key=lambda item_id: self.price(item_id) or 0, reverse=reverse) + unknown

    def price(self, item_id: ItemId) -> int | None:
        """The stored price, or None when unknown or set aside by a suspicious reading."""
        entry = self._entries.get(item_id)
        if entry is None or SUSPICIOUS_FIELD in entry:
            return None
        return known_price(entry.get(self._field))

    def saved_price(self, item_id: ItemId) -> int | None:
        """The stored price, even when set aside by a suspicious reading: what the next reading is
        compared with, so the same misreading is refused again."""
        entry = self._entries.get(item_id)
        return None if entry is None else known_price(entry.get(self._field))

    def is_suspicious(self, item_id: ItemId) -> bool:
        """True while the item's last reading was suspicious."""
        entry = self._entries.get(item_id)
        return entry is not None and SUSPICIOUS_FIELD in entry

    def updated(self, item_id: ItemId) -> datetime | None:
        """When the stored price was observed; None when there is none (or it is set aside)."""
        if self.price(item_id) is None:
            return None
        return parse_timestamp(self._entries[item_id].get("time_updated"))

    def is_fresh(self, item_id: ItemId, threshold_hours: int) -> bool:
        """A price is fresh only if it is known and was observed recently."""
        return is_fresh(self.updated(item_id), threshold_hours, clock.now())

    def set_price(self, item_id: ItemId, price: int, *, observed: datetime | None = None) -> None:
        """Store a known price and its time, saved at once; it clears a suspicious mark. ``observed``
        is when the price was seen, for one copied from another book; by default, now.
        Anything but a positive whole number raises ValueError.
        """
        if known_price(price) is None:
            raise ValueError(f"not a valid price for item {item_id}: {price!r}")
        when = observed if observed is not None else clock.now()

        def change(entries: dict[ItemId, E]) -> bool:
            entry = entries.setdefault(item_id, {})
            self._write_price(entry, price)
            entry["time_updated"] = when.isoformat()
            entry.pop(SUSPICIOUS_FIELD, None)
            return True

        self._update(change)

    def mark_suspicious(self, item_id: ItemId) -> None:
        """A suspicious reading makes the item incomplete; the old price stays in the file, unused:
        a lot that cannot be read reliably may be missing from the market, so the item may not be
        buyable and craftable now, and a calculation with the old price would not be useful."""

        def change(entries: dict[ItemId, E]) -> bool:
            entries.setdefault(item_id, {})[SUSPICIOUS_FIELD] = clock.now().isoformat()
            return True

        self._update(change)

    def ensure_records(self, item_ids: Iterable[ItemId]) -> None:
        """Create an empty record for each item without one, so it stays listed while its price is
        unknown. The file is read and saved once for all of them: an update may list thousands."""
        wanted = list(item_ids)
        if not wanted:
            return

        def change(entries: dict[ItemId, E]) -> bool:
            missing = [item_id for item_id in wanted if item_id not in entries]
            for item_id in missing:
                entries[item_id] = {}
            return bool(missing)

        self._update(change)

    def _update(self, change: Callable[[dict[ItemId, E]], bool]) -> None:
        """Read the file again, apply ``change`` to what it holds now and save it if ``change``
        changed something. Memory takes the file's content only once it is saved, in id order."""
        entries = dict(self._load(self._path))  # DataFileError: the file is not written
        if change(entries):
            save_by_id(entries, self._path)
        self._entries = dict(sorted(entries.items()))


# Code that takes either book: the price steps and the window's dialogs
type AnyPriceBook = PriceBook[ItemEntry] | PriceBook[ResourceEntry]
