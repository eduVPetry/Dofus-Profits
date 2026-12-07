"""Write-through price store for one JSON file (items or resources).

Every price is saved as soon as it is set (REL-02): an interrupted batch keeps
everything read before the interruption. An unknown price is never written
(Q-01), and an existing valid price is never replaced by an unknown one (D-8).

Existing files keep their format: name-keyed records with ``sell_price`` (items)
or ``price`` (resources) and ``time_updated``. Fields that older versions
stored (``craft_cost``, ``profit``, ``roi``) are left as they are and ignored:
those values are now always computed from current prices (BL-02).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from . import clock
from .io_utils import load_items, load_resources, save_data
from .pricing import is_fresh, known_price, parse_timestamp


class PriceBook:
    def __init__(self, path: Path, field: str, entries: dict[str, Any]) -> None:
        self._path = path
        self._field = field
        self._entries = entries

    @classmethod
    def items(cls, path: Path) -> PriceBook:
        return cls(path, "sell_price", dict(load_items(path)))

    @classmethod
    def resources(cls, path: Path) -> PriceBook:
        return cls(path, "price", dict(load_resources(path)))

    def names(self) -> list[str]:
        return list(self._entries)

    def price(self, name: str) -> int | None:
        entry = self._entries.get(name)
        return known_price(entry.get(self._field)) if isinstance(entry, dict) else None

    def is_fresh(self, name: str, threshold_hours: int) -> bool:
        """A price is fresh only if it is known and was observed recently."""
        if self.price(name) is None:
            return False
        return is_fresh(parse_timestamp(self._entries[name].get("time_updated")), threshold_hours, clock.now())

    def set_price(self, name: str, price: int) -> None:
        if known_price(price) is None:
            raise ValueError(f"not a valid price for {name!r}: {price!r}")
        entry = self._entries.setdefault(name, {})
        entry[self._field] = price
        entry["time_updated"] = clock.now().isoformat()
        save_data(self._entries, self._path)

    def ensure_record(self, name: str) -> None:
        """Create an empty record so the item stays listed while its price is unknown."""
        if name not in self._entries:
            self._entries[name] = {}
            save_data(self._entries, self._path)
