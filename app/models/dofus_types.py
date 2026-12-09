"""The shapes of the saved JSON records. The loaders in ``io_utils`` check every field named here
when a file is read (their rules are kept in step by tests/test_io_utils.py); the rest of the
program can then rely on them."""

from typing import TypedDict


class PriceEntry(TypedDict, total=False):
    """What items and resources have alike: the time the price was read, and the suspicious-reading mark."""

    time_updated: str
    suspicious_reading: str  # when a reading was suspicious: the stored price is not used while this is set


class ItemEntry(PriceEntry, total=False):
    """An item's record in a profession's price file."""

    sell_price: int
    # Stored by older versions, left as they are and never read: always computed from current prices
    craft_cost: int
    profit: int
    roi: float


Recipe = dict[str, int]


class _RecipeRequired(TypedDict):
    """The part of a recipe record that is always present."""

    recipe: Recipe


class RecipeEntry(_RecipeRequired, total=False):
    """A recipe record: the ingredients with their quantities, and the level when known."""

    # Absent (or null in files written by older versions) when the level is unknown,
    # e.g. for a recipe typed by the user. Only level sorting and filtering need it.
    level: int | None


class ResourceEntry(PriceEntry, total=False):
    """A resource's record in a server's price file."""

    price: int
