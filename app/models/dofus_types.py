"""The shapes of the saved JSON records. The loaders in ``io_utils`` check every field named here
when a file is read (their rules are kept in step by tests/models/test_io_utils.py); the rest of the
program can then rely on them."""

from typing import TypedDict

from .i18n import N_, _

# The in-game markets, in the order their prices are read, as the files name them; each is shown
# with ``market_label``, in the interface's language
MARKETS = (N_("equipment"), N_("resources"), N_("consumables"), N_("runes"), N_("souls"), N_("creatures"))

# The kinds of item the window has a tab for, each listing the items of some markets. Every market
# is in one kind, so every item is on a tab: a rune is a resource, as the API lists it, and a soul
# stone or anything from the creature market (a capturing net, a pet) a consumable. An item the
# catalogue does not have (its market unknown) is equipment.
KIND_MARKETS: dict[str, tuple[str, ...]] = {
    "equipment": ("equipment",),
    "consumables": ("consumables", "souls", "creatures"),
    "resources": ("resources", "runes"),
}
MARKET_KINDS: dict[str, str] = {market: kind for kind, markets in KIND_MARKETS.items() for market in markets}
DEFAULT_KIND = "equipment"

# The game's id of an item (``ankama_id``): the same in every language, and never shared by two items
ItemId = int


class PriceEntry(TypedDict, total=False):
    """What items and resources have alike: all of it. The two names keep apart, in the code, the
    prices a profession's items are sold at and the prices its resources are bought at."""

    price: int
    time_updated: str
    suspicious_reading: str  # when a reading was suspicious: the stored price is not used while this is set


class ItemEntry(PriceEntry, total=False):
    """An item's record in a profession's price file."""


class ResourceEntry(PriceEntry, total=False):
    """A resource's record in a server's price file."""


# ---- the files keyed by the game's id (``data/game/``); JSON keys are text, so ids are stored as text
class _GameItemRequired(TypedDict):
    """The part of a catalogue record that is always present."""

    name: str  # in the game's language, as the market shows it
    market: str  # one of MARKETS


class GameItem(_GameItemRequired, total=False):
    """An item of the game's catalogue (``data/game/items.<language>.json``), by its id."""

    level: int  # absent when the API gives none
    type: str  # the item's type in the game's language ("Sword", "Hat"…), absent when the API gives none
    set: str  # the name of the set the item belongs to, in the game's language; absent when it is in none
    single: bool  # true when sold one by one in a market of lots (a pet); absent otherwise
    icon: int  # the id of the item's picture in the API (``services/item_icons``), absent when the API gives none


IdRecipe = dict[ItemId, int]  # ingredient id -> quantity


class IdRecipeEntry(TypedDict):
    """A recipe record (``data/game/recipes/<profession>.json``): the ingredients' ids with their
    quantities. The item's name and level are in the catalogue."""

    recipe: IdRecipe


def market_label(market: str) -> str:
    """How a market is shown, in the interface's language ("resources" is "recursos" in Portuguese)."""
    return _(market)
