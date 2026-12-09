"""The shapes of the saved JSON records. The loaders in ``io_utils`` check every field named here
when a file is read (their rules are kept in step by tests/test_io_utils.py); the rest of the
program can then rely on them."""

from typing import TypedDict

# The in-game markets, in the order their prices are read
MARKETS = ("equipamentos", "recursos", "consumíveis")

# The game's id of an item (``ankama_id``): the same in every language, and never shared by two items
ItemId = int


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


# ---- the files keyed by the game's id (``data/game/``); JSON keys are text, so ids are stored as text
class _GameItemRequired(TypedDict):
    """The part of a catalogue record that is always present."""

    name: str  # in the game's language, as the market shows it
    market: str  # one of MARKETS


class GameItem(_GameItemRequired, total=False):
    """An item of the game's catalogue (``data/game/items.json``), by its id."""

    level: int  # absent when the API gives none
    type: str  # the item's type in the game ("Espada", "Chapéu"…), absent when the API gives none


IdRecipe = dict[ItemId, int]  # ingredient id -> quantity


class IdRecipeEntry(TypedDict):
    """A recipe record (``data/game/recipes/<profession>.json``): the ingredients' ids with their
    quantities. The item's name and level are in the catalogue."""

    recipe: IdRecipe
