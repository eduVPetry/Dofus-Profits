from typing import TypedDict


class ItemEntry(TypedDict, total=False):
    sell_price: int
    craft_cost: int
    profit: int
    roi: float
    time_updated: str
    suspicious_reading: str  # D-11: the stored price is not used while this is set


Recipe = dict[str, int]


class _RecipeRequired(TypedDict):
    recipe: Recipe


class RecipeEntry(_RecipeRequired, total=False):
    # Absent (or null in files written by older versions) when the level is unknown,
    # e.g. for a recipe typed by the user. Only level sorting and filtering need it.
    level: int | None


class ResourceEntry(TypedDict, total=False):
    price: int
    time_updated: str
    suspicious_reading: str  # D-11: the stored price is not used while this is set
