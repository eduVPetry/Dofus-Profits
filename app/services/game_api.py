"""Recipes and the game's catalogue, downloaded from the community API (api.dofusdu.de).

Each download is in one game language, the one played: the API has the same items and ids in each,
their names in that language, and asking for all five takes five times as long. Another language's catalogue
is downloaded when the player changes to it (``download_catalogue``). Every category is fetched and
checked before anything is written, and the files are then replaced all together, so a download or
a save that fails leaves the files on disk as they were.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from contextlib import suppress
from pathlib import Path
from types import TracebackType
from typing import Any, Self

import requests
from requests.adapters import HTTPAdapter
from urllib3.connectionpool import ConnectionPool
from urllib3.exceptions import MaxRetryError, ResponseError
from urllib3.response import BaseHTTPResponse
from urllib3.util.retry import Retry

from ..models.dofus_types import GameItem, IdRecipeEntry, ItemId
from ..models.i18n import _
from ..models.io_utils import save_all_by_id
from ..models.languages import DEFAULT_LANGUAGE, LANGUAGES
from ..models.path_utils import get_game_dir, get_game_items_path, get_game_recipes_path
from ..models.professions import ITEM_TYPE_TO_PROFESSION, PROFESSION_TO_ITEM_TYPE
from .https import HttpsSession

API = "https://api.dofusdu.de/dofus3/v1"

HEADERS: dict[str, str] = {"accept": "application/json"}
PARAMS: dict[str, str | int] = {
    "sort[level]": "desc",
    "filter[min_level]": 1,
    "filter[max_level]": 200,
}

# Each category's path under the API's items, in any language
CATEGORY_PATHS: dict[str, str] = {
    "equipments": "equipment/all",
    "resources": "resources/all",
    "consumables": "consumables/all",
}


def category_urls(language: str) -> dict[str, str]:
    """Each category's address in a game ``language`` (``pt``, ``en``, ``fr``, ``es`` or ``de``): the
    same items and ids in each, their names and types' names in that language."""
    if language not in LANGUAGES:
        raise ValueError(f"unknown game language: {language!r}")
    return {category: f"{API}/{language}/items/{path}" for category, path in CATEGORY_PATHS.items()}


# The market of each category's items, as the rest of the program names it
CATEGORY_MARKETS: dict[str, str] = {
    "equipments": "equipment",
    "resources": "resources",
    "consumables": "consumables",
}

# The item types the game sells in a market of their own, by the type's id (the same in every
# language), whatever the category the API lists them in. The API does not say which market sells
# an item: this is the game's knowledge, kept by hand. The runes are listed with the resources and the
# soul stones with the consumables; what the creature market sells is spread over the three categories.
# The soul market also sells full soul stones and souls, but nobody manufactures them, so they are left
# where the API puts them.
TYPE_MARKETS: dict[int, str] = {
    133: "runes",  # Smithmagic rune
    140: "runes",  # Transcendence Rune
    144: "runes",  # Smithmagic potion
    149: "runes",  # Smithmagic Engraving
    184: "runes",  # Smithmagic orb
    197: "runes",  # Astral Rune
    259: "runes",  # Smithmagic Shard
    260: "runes",  # Smithmagic Gem
    274: "runes",  # Dracorune
    275: "runes",  # Dracorune Fragment
    189: "souls",  # Soul stone
    1: "creatures",  # Pet
    75: "creatures",  # Pet Food
    173: "creatures",  # Mount potion
    180: "creatures",  # Petsmount
    205: "creatures",  # Capturing net
    221: "creatures",  # Tamed Mount
    242: "creatures",  # Seemyool
    245: "creatures",  # Rhineetle
    247: "creatures",  # Dragoturkey
    249: "creatures",  # Makina
    257: "creatures",  # Paddock Fuel
}

# The types the creature market sells one by one, as the equipment market does; it sells the others in lots
SINGLE_TYPES = frozenset(
    {
        1,  # Pet
        180,  # Petsmount
        221,  # Tamed Mount
        242,  # Seemyool
        245,  # Rhineetle
        247,  # Dragoturkey
    }
)


def item_market(category: str, item: dict[str, Any]) -> str:
    """The market that sells ``item``: its type's own market, else its category's."""
    type_id = _item_id(_fields(item.get("type")).get("id"))
    own = TYPE_MARKETS.get(type_id) if type_id is not None else None
    return own or CATEGORY_MARKETS[category]


class ApiError(Exception):
    """The API refresh failed or returned unusable data. Nothing was written, so the local copy stays usable."""


# The longest wait a busy API may ask for before a request is tried again. The window is locked,
# and cannot close, until the download ends
RETRY_AFTER_MAX_SECONDS = 10


class BoundedRetry(Retry):
    """Retries that honour the server's ``Retry-After`` up to ``RETRY_AFTER_MAX_SECONDS``. Asked to
    wait longer, they give up at once: trying sooner than asked would only add to the API's load."""

    def increment(
        self,
        method: str | None = None,
        url: str | None = None,
        response: BaseHTTPResponse | None = None,
        error: Exception | None = None,
        _pool: ConnectionPool | None = None,
        _stacktrace: TracebackType | None = None,
    ) -> Self:
        """The retries left after a failed request; raises ``MaxRetryError`` to stop retrying."""
        if response is not None and _pool is not None:
            wait = self.get_retry_after(response)
            if wait is not None and wait > RETRY_AFTER_MAX_SECONDS:
                reason = ResponseError(ResponseError.SPECIFIC_ERROR.format(status_code=response.status))
                raise MaxRetryError(_pool, url or "", reason)
        return super().increment(method, url, response, error, _pool, _stacktrace)


def make_session() -> requests.Session:
    """Create an HTTPS-only requests session with retry/backoff."""
    session = HttpsSession()
    session.headers.update(HEADERS)

    retry = BoundedRetry(
        total=5,
        backoff_factor=0.5,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=frozenset(["GET"]),
        raise_on_status=False,
    )
    session.mount("https://", HTTPAdapter(max_retries=retry))
    return session


def fetch_json(session: requests.Session, url: str, params: dict[str, Any]) -> object:
    """The decoded JSON body, not yet trusted: ``validate_payload`` checks its shape."""
    r = session.get(url, params=params, timeout=30)
    r.raise_for_status()
    body: object = r.json()
    return body


def validate_payload(category: str, payload: object) -> dict[str, Any]:
    """Reject a response that cannot be a full item list, so it never replaces local data."""
    if not isinstance(payload, dict):
        raise ApiError(_("unexpected answer from the API for {category}: expected an object").format(category=category))
    items = payload.get("items")
    if not isinstance(items, list) or not items:
        raise ApiError(
            _("unexpected answer from the API for {category}: item list missing or empty").format(category=category)
        )
    unnamed = sum(1 for item in items if not (isinstance(item, dict) and isinstance(item.get("name"), str)))
    if unnamed:
        raise ApiError(
            _("unexpected answer from the API for {category}: {count} item(s) without a name").format(
                category=category, count=unnamed
            )
        )
    return payload


def download_all(session: requests.Session, language: str) -> dict[str, dict[str, Any]]:
    """Every category's items in ``language``, fetched and checked; any failure raises ApiError
    before anything is written."""
    data: dict[str, dict[str, Any]] = {}
    for category, url in category_urls(language).items():
        try:
            payload = fetch_json(session, url, PARAMS)
        except requests.RequestException as exc:
            raise ApiError(
                _("failed to download {category} ({kind}: {error})").format(
                    category=category, kind=exc.__class__.__name__, error=exc
                )
            ) from exc
        except ValueError as exc:  # the body is not JSON
            raise ApiError(_("the API's answer for {category} is not valid JSON").format(category=category)) from exc
        data[category] = validate_payload(category, payload)
    return data


def _item_id(value: object) -> ItemId | None:
    """The id the API gives (an item's or a type's), or None when it gives none usable. A negative
    one is not: the saved files could not be read back (``io_utils._is_id``)."""
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def _fields(value: object) -> dict[str, Any]:
    """The fields of an object inside an item; none when the API gives anything else in its place."""
    return value if isinstance(value, dict) else {}


# The address of an item's picture, as the API gives it (``image_urls``): its id, then its size
_ICON_URL = re.compile(r"/img/item/(\d+)-\d+\.png$")


def icon_id(item: dict[str, Any]) -> int | None:
    """The id of the item's picture: not the item's own id, since several items may share a picture.
    The API gives only the picture's address, which holds it; None when it gives none."""
    url = _fields(item.get("image_urls")).get("icon")
    found = _ICON_URL.search(url) if isinstance(url, str) else None
    return int(found.group(1)) if found else None


def build_game_items(data: dict[str, dict[str, Any]]) -> dict[ItemId, GameItem]:
    """Every item with an id and a name, by its id: its market (``item_market``), and its level,
    type and set when the API gives them. An item's set comes with it (``parent_set``), the same as
    the API's set list (``/sets``) says, so the sets need no download of their own."""
    items: dict[ItemId, GameItem] = {}
    for category, payload in data.items():
        for item in payload.get("items", []):
            item_id, name = _item_id(item.get("ankama_id")), item.get("name")
            if item_id is None or not isinstance(name, str) or not name:
                continue
            entry: GameItem = {"name": name, "market": item_market(category, item)}
            if _item_id(_fields(item.get("type")).get("id")) in SINGLE_TYPES:
                entry["single"] = True
            level = item.get("level")
            if isinstance(level, int) and not isinstance(level, bool):
                entry["level"] = level
            item_type = _fields(item.get("type")).get("name")
            if isinstance(item_type, str) and item_type:
                entry["type"] = item_type
            item_set = _fields(item.get("parent_set")).get("name")  # only equipment belongs to sets
            if isinstance(item_set, str) and item_set:
                entry["set"] = item_set
            icon = icon_id(item)
            if icon is not None:
                entry["icon"] = icon
            items[item_id] = entry
    return items


def _ingredients(recipe: object, items: dict[ItemId, GameItem]) -> dict[ItemId, int] | None:
    """The ingredients' ids with their quantities, or None when any of them cannot be relied on: not in
    the catalogue, or without a positive whole quantity. Leaving out only that ingredient, or counting
    it 0, would make the item look cheaper to manufacture than it is."""
    if not isinstance(recipe, list) or not recipe:
        return None
    ingredients: dict[ItemId, int] = {}
    for component in map(_fields, recipe):
        ingredient, quantity = _item_id(component.get("item_ankama_id")), component.get("quantity")
        if ingredient is None or ingredient not in items:
            return None
        if not isinstance(quantity, int) or isinstance(quantity, bool) or quantity < 1:
            return None
        ingredients[ingredient] = quantity
    return ingredients


def build_recipes_by_id(
    items: dict[ItemId, GameItem], *collections: dict[str, Any]
) -> dict[str, dict[ItemId, IdRecipeEntry]]:
    """The recipes per profession by item id; every profession is a key. An item's profession comes
    from its type's id, so a download in any language sorts alike. An item without a recipe,
    of no known profession, or missing from the catalogue is left out, and so is one with an
    ingredient that cannot be relied on (``_ingredients``): its cost is then unknown, never too low."""
    recipes: dict[str, dict[ItemId, IdRecipeEntry]] = {p: {} for p in PROFESSION_TO_ITEM_TYPE}
    for coll in collections:
        for item in coll.get("items", []):
            item_id = _item_id(item.get("ankama_id"))
            # By the type's id, the same in every language (a type's name is in the game's)
            type_id = _item_id(_fields(item.get("type")).get("id"))
            profession = ITEM_TYPE_TO_PROFESSION.get(type_id) if type_id is not None else None
            if item_id is None or item_id not in items or not profession:
                continue
            ingredients = _ingredients(item.get("recipe"), items)
            if ingredients is not None:
                recipes[profession][item_id] = {"recipe": ingredients}
    return recipes


def download_from_api(language: str) -> None:  # pragma: no mutate
    """Download the recipes, by item id, and the catalogue in the game's ``language``, and save them,
    replacing the files of the last download (``data/game/``). The recipes are the same in every
    language (sorted by the type's id). The other languages' catalogues are then removed: older than
    the recipes, they may lack an item. Each is downloaded again if the player changes to it."""
    print(_("Updating the recipes from the API."))

    # Fetch and validate every category before writing anything: a failure halfway must not leave a
    # mix of new and old files
    print(_("→ Downloading categories..."))
    data = download_all(make_session(), language)

    print(_("→ Building the map of IDs and recipes..."))
    catalogue = build_game_items(data)
    recipes = build_recipes_by_id(catalogue, *data.values())
    if not any(recipes.values()):
        raise ApiError(_("the API returned no recipe it could read"))

    print(_("→ Saving files..."))
    files: dict[Path, Mapping[ItemId, object]] = {get_game_recipes_path(p): by_id for p, by_id in recipes.items()}
    files[get_game_items_path(language)] = catalogue
    save_all_by_id(get_game_dir(), files)  # a mix of new recipes and an old catalogue would not match
    for other in LANGUAGES.keys() - {language}:
        with suppress(OSError):  # still there, it only lacks the newest items until the next download
            get_game_items_path(other).unlink(missing_ok=True)

    print(_("Recipes updated from the API."), end="\n\n")


def download_catalogue(language: str) -> None:
    """Download only the catalogue in ``language``, for a player changing the game's language: the
    recipes on disk, and the other languages' catalogues, are left as they are."""
    catalogue = build_game_items(download_all(make_session(), language))
    save_all_by_id(get_game_dir(), {get_game_items_path(language): catalogue})


if __name__ == "__main__":
    download_from_api(DEFAULT_LANGUAGE)
