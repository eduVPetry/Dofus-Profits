from typing import TypedDict


class ItemEntry(TypedDict, total=False):
    sell_price: int
    craft_cost: int
    profit: int
    roi: float
    time_updated: str


Recipe = dict[str, int]


class RecipeEntry(TypedDict):
    recipe: Recipe
    level: int


class ResourceEntry(TypedDict, total=False):
    price: int
    time_updated: str
