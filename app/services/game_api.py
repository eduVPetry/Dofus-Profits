"""Recipes and the game's catalogue, downloaded from the community API (api.dofusdu.de).

Every category is fetched and checked before anything is written, so a failed download
leaves the files on disk as they were.
"""

from __future__ import annotations

from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from ..models.dofus_types import GameItem, IdRecipeEntry, ItemId, RecipeEntry
from ..models.io_utils import save_by_id, save_csv_data, save_data
from ..models.path_utils import get_game_data_dir, get_game_items_path, get_game_recipes_path, get_recipes_dir
from ..models.professions import ITEM_TYPE_TO_PROFESSION, PROFESSION_TO_ITEM_TYPE

BASE = "https://api.dofusdu.de/dofus3/v1/pt/items"

HEADERS: dict[str, str] = {"accept": "application/json"}
PARAMS: dict[str, str | int] = {
    "sort[level]": "desc",
    "filter[min_level]": 1,
    "filter[max_level]": 200,
}

CATEGORIES: dict[str, str] = {
    "equipments": f"{BASE}/equipment/all",
    "resources": f"{BASE}/resources/all",
    "consumables": f"{BASE}/consumables/all",
}

# The market of each category's items, as the rest of the program names it
CATEGORY_MARKETS: dict[str, str] = {
    "equipments": "equipamentos",
    "resources": "recursos",
    "consumables": "consumíveis",
}


class ApiError(Exception):
    """The API refresh failed or returned unusable data. Nothing was written, so the local copy stays usable."""


def make_session() -> requests.Session:
    """Create a requests session with retry/backoff."""
    session = requests.Session()
    session.headers.update(HEADERS)

    retry = Retry(
        total=5,
        backoff_factor=0.5,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=frozenset(["GET"]),
        raise_on_status=False,
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("http://", adapter)
    session.mount("https://", adapter)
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
        raise ApiError(f"resposta inesperada da API para {category}: esperado um objeto")
    items = payload.get("items")
    if not isinstance(items, list) or not items:
        raise ApiError(f"resposta inesperada da API para {category}: lista de itens ausente ou vazia")
    unnamed = sum(1 for item in items if not (isinstance(item, dict) and isinstance(item.get("name"), str)))
    if unnamed:
        raise ApiError(f"resposta inesperada da API para {category}: {unnamed} item(ns) sem nome")
    return payload


def download_all(session: requests.Session) -> dict[str, dict[str, Any]]:
    """Every category's items, fetched and checked; any failure raises ApiError before anything is written."""
    data: dict[str, dict[str, Any]] = {}
    for category, url in CATEGORIES.items():
        try:
            payload = fetch_json(session, url, PARAMS)
        except requests.RequestException as exc:
            raise ApiError(f"falha ao baixar {category} ({exc.__class__.__name__}: {exc})") from exc
        except ValueError as exc:  # the body is not JSON
            raise ApiError(f"resposta da API para {category} não é JSON válido") from exc
        data[category] = validate_payload(category, payload)
    return data


def build_id_name_map(*collections: dict[str, Any]) -> dict[int, str]:
    """Map ankama_id -> name across multiple item collections."""
    id_to_name: dict[int, str] = {}
    for coll in collections:
        for item in coll.get("items", []):
            # Some endpoints may have missing fields; guard accordingly.
            ankama_id = item.get("ankama_id")
            name = item.get("name")
            if ankama_id is not None and name:
                id_to_name[ankama_id] = name
    return id_to_name


def build_recipes(id_to_name: dict[int, str], *collections: dict[str, Any]) -> dict[str, Any]:
    """Build recipes per profession from multiple item collections."""
    recipes: dict[str, dict[str, Any]] = {p: {} for p in PROFESSION_TO_ITEM_TYPE.keys()}

    for coll in collections:
        for item in coll.get("items", []):
            recipe = item.get("recipe")
            if not recipe:
                continue

            # Determine profession by the equipment's type
            item_type = (item.get("type") or {}).get("name", "")
            profession = ITEM_TYPE_TO_PROFESSION.get(item_type)
            if not profession:
                continue

            # Translate recipe component IDs -> names
            recipe_dict: dict[str, int] = {}
            for component in recipe:
                rid = component.get("item_ankama_id")
                qty = component.get("quantity", 0)
                rname = id_to_name.get(rid)
                if rname:  # skip if we couldn't resolve the name
                    recipe_dict[rname] = qty

            eq_name = item.get("name")
            level = item.get("level")
            if eq_name and recipe_dict:
                entry: RecipeEntry = {"recipe": recipe_dict}
                if isinstance(level, int) and not isinstance(level, bool):
                    entry["level"] = level  # an unknown level is left out, never stored as null or 0
                recipes[profession][eq_name] = entry

    return recipes


def _item_id(value: object) -> ItemId | None:
    """The item id the API gives, or None when it gives none usable."""
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def build_game_items(data: dict[str, dict[str, Any]]) -> dict[ItemId, GameItem]:
    """Every item with an id and a name, by its id: its market (from its category), and its level
    and type when the API gives them."""
    items: dict[ItemId, GameItem] = {}
    for category, payload in data.items():
        for item in payload.get("items", []):
            item_id, name = _item_id(item.get("ankama_id")), item.get("name")
            if item_id is None or not isinstance(name, str) or not name:
                continue
            entry: GameItem = {"name": name, "market": CATEGORY_MARKETS[category]}
            level = item.get("level")
            if isinstance(level, int) and not isinstance(level, bool):
                entry["level"] = level
            item_type = (item.get("type") or {}).get("name")
            if isinstance(item_type, str) and item_type:
                entry["type"] = item_type
            items[item_id] = entry
    return items


def build_recipes_by_id(
    items: dict[ItemId, GameItem], *collections: dict[str, Any]
) -> dict[str, dict[ItemId, IdRecipeEntry]]:
    """The recipes per profession by item id, with the same rules as ``build_recipes``: an item
    of no known profession is left out, and so is an ingredient the catalogue does not have."""
    recipes: dict[str, dict[ItemId, IdRecipeEntry]] = {p: {} for p in PROFESSION_TO_ITEM_TYPE}
    for coll in collections:
        for item in coll.get("items", []):
            item_id = _item_id(item.get("ankama_id"))
            profession = ITEM_TYPE_TO_PROFESSION.get((item.get("type") or {}).get("name", ""))
            if not item.get("recipe") or item_id not in items or not profession:
                continue
            ingredients: dict[ItemId, int] = {}
            for component in item["recipe"]:
                ingredient = _item_id(component.get("item_ankama_id"))
                if ingredient in items:
                    ingredients[ingredient] = component.get("quantity", 0)
            if ingredients:
                recipes[profession][item_id] = {"recipe": ingredients}
    return recipes


def download_from_api() -> None:  # pragma: no mutate
    """Download the recipes and the catalogue and save them, replacing the files of the last download."""
    print("Atualizando as receitas pela API.")

    session = make_session()

    # Fetch and validate all categories before writing anything: a failure halfway must not
    # leave a mix of new and old files
    print("→ Baixando categorias...")
    data = download_all(session)

    # Build a global ID -> name map from all categories
    print("→ Construindo mapa de IDs e receitas...")
    id_to_name = build_id_name_map(*data.values())

    # Build recipes
    recipes = build_recipes(id_to_name, *data.values())
    if not any(recipes.values()):
        raise ApiError("a API não retornou nenhuma receita reconhecível")

    # Save all JSON to recipes/
    print("→ Salvando arquivos...")
    recipes_dir = get_recipes_dir()

    for profession, payload in recipes.items():
        recipe_filename = recipes_dir / f"{profession}.json"
        save_data(payload, recipe_filename)

    # Save item names CSVs to game_data/
    game_data_dir = get_game_data_dir()

    for category in CATEGORIES.keys():
        csv_path = game_data_dir / f"{category}.csv"
        save_csv_data(data[category]["items"], csv_path, fields=["name"])

    # The same, keyed by the game's item id
    items = build_game_items(data)
    for profession, by_id in build_recipes_by_id(items, *data.values()).items():
        save_by_id(by_id, get_game_recipes_path(profession))
    save_by_id(items, get_game_items_path())

    print("Receitas atualizadas pela API.", end="\n\n")


if __name__ == "__main__":
    download_from_api()
