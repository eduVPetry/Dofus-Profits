"""The shapes of the saved JSON records. The loaders in ``io_utils`` check every field named here
when a file is read (their rules are kept in step by tests/test_io_utils.py); the rest of the
program can then rely on them."""

from typing import TypedDict


class PriceEntry(TypedDict, total=False):
    """What items and resources have alike: the time the price was read, and D-11's mark."""

    time_updated: str
    suspicious_reading: str  # D-11: the stored price is not used while this is set


class ItemEntry(PriceEntry, total=False):
    sell_price: int
    # Stored by versions before BL-02, left as they are and never read: always computed now
    craft_cost: int
    profit: int
    roi: float


Recipe = dict[str, int]


class _RecipeRequired(TypedDict):
    recipe: Recipe


class RecipeEntry(_RecipeRequired, total=False):
    # Absent (or null in files written by older versions) when the level is unknown,
    # e.g. for a recipe typed by the user. Only level sorting and filtering need it.
    level: int | None


class ResourceEntry(PriceEntry, total=False):
    price: int
